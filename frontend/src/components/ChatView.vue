<script setup>
import { nextTick, onMounted, ref, watch } from "vue";
import { apiRequest } from "../api.js";

const props = defineProps({
  namespace: { type: String, required: true },
  apiKey: { type: String, default: "" },
  token: { type: String, default: "" },
});
const emit = defineEmits(["toast"]);

const welcomeText = "你好，我可以检索你的个人知识库和系统公共知识库，并为关键结论附上可核对的引用。";
const conversations = ref([]);
const conversationId = ref(null);
const messages = ref([]);
const citations = ref([]);
const question = ref("");
const mode = ref("hybrid");
const topK = ref(6);
const sending = ref(false);
const historyLoading = ref(false);
const historyOpen = ref(false);
const messagesEl = ref(null);
const textareaEl = ref(null);
const evidenceEl = ref(null);
let localMessageId = 0;

function auth() { return { apiKey: props.apiKey, token: props.token }; }
function welcomeMessage() { return { id: `welcome-${++localMessageId}`, role: "assistant", text: welcomeText, citations: [], welcome: true }; }
function resetMessages() { messages.value = [welcomeMessage()]; citations.value = []; }
function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}

function escapeHtml(value) {
  return value.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
}

function formatAnswer(value, refs = []) {
  const known = new Set(refs.map((item) => item.reference));
  let html = escapeHtml(value || "");
  html = html.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(/\[(S\d+)\]/g, (all, reference) => known.has(reference) ? `<button class="citation-inline" type="button" data-reference="${reference}">${reference}</button>` : all);
  return html.replace(/\n/g, "<br>");
}

async function scrollToBottom(behavior = "smooth") {
  await nextTick();
  messagesEl.value?.scrollTo({ top: messagesEl.value.scrollHeight, behavior });
}

function resizeInput() {
  if (!textareaEl.value) return;
  textareaEl.value.style.height = "auto";
  textareaEl.value.style.height = `${Math.min(textareaEl.value.scrollHeight, 140)}px`;
}

async function loadConversation(id) {
  try {
    const detail = await apiRequest(`/v1/conversations/${encodeURIComponent(id)}`, auth());
    conversationId.value = detail.conversation_id;
    messages.value = detail.messages.length
      ? detail.messages.map((message) => ({ id: `stored-${message.message_id}`, role: message.role, text: message.content, citations: message.citations || [] }))
      : [welcomeMessage()];
    const lastAssistant = [...detail.messages].reverse().find((message) => message.role === "assistant");
    citations.value = lastAssistant?.citations || [];
    historyOpen.value = false;
    await scrollToBottom("auto");
  } catch (error) {
    emit("toast", `读取历史对话失败：${error.message}`, "error");
  }
}

async function loadConversations(selectLatest = false) {
  historyLoading.value = true;
  try {
    conversations.value = await apiRequest(`/v1/conversations?${new URLSearchParams({ namespace: props.namespace })}`, auth());
    if (selectLatest && conversations.value.length) await loadConversation(conversations.value[0].conversation_id);
    else if (conversationId.value && !conversations.value.some((item) => item.conversation_id === conversationId.value)) newConversation();
  } catch (error) {
    conversations.value = [];
    emit("toast", `读取对话列表失败：${error.message}`, "error");
  } finally {
    historyLoading.value = false;
  }
}

function newConversation() {
  conversationId.value = null;
  resetMessages();
  historyOpen.value = false;
  nextTick(() => textareaEl.value?.focus());
}

async function deleteConversation(item) {
  if (!confirm(`确定删除对话“${item.title}”吗？`)) return;
  try {
    await apiRequest(`/v1/conversations/${encodeURIComponent(item.conversation_id)}`, { ...auth(), method: "DELETE" });
    if (conversationId.value === item.conversation_id) newConversation();
    await loadConversations();
    emit("toast", "历史对话已删除", "success");
  } catch (error) {
    emit("toast", `删除对话失败：${error.message}`, "error");
  }
}

async function ask(prefilled = "") {
  if (prefilled) question.value = prefilled;
  const text = question.value.trim();
  if (!text || sending.value) return;
  messages.value.push({ id: `local-${++localMessageId}`, role: "user", text, citations: [] });
  question.value = ""; resizeInput(); sending.value = true;
  const pendingId = `local-${++localMessageId}`;
  messages.value.push({ id: pendingId, role: "assistant", text: "正在检索个人与公共证据并生成回答…", citations: [], pending: true });
  await scrollToBottom();
  try {
    const data = await apiRequest("/v1/chat", {
      ...auth(),
      method: "POST",
      body: JSON.stringify({
        question: text,
        conversation_id: conversationId.value,
        namespace: props.namespace,
        mode: mode.value,
        top_k: Number(topK.value),
        filters: {},
      }),
    });
    conversationId.value = data.conversation_id;
    const index = messages.value.findIndex((item) => item.id === pendingId);
    messages.value[index] = { id: pendingId, role: "assistant", text: data.answer, citations: data.citations || [] };
    citations.value = data.citations || [];
    await loadConversations();
  } catch (error) {
    const index = messages.value.findIndex((item) => item.id === pendingId);
    messages.value[index] = { id: pendingId, role: "assistant", text: `请求失败：${error.message}`, citations: [], error: true };
    emit("toast", `问答失败：${error.message}`, "error");
  } finally {
    sending.value = false; await scrollToBottom(); textareaEl.value?.focus();
  }
}

function onQuestionKeydown(event) {
  if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); ask(); }
}

async function focusCitation(reference) {
  await nextTick();
  const card = evidenceEl.value?.querySelector(`[data-evidence="${reference}"]`);
  if (!card) return;
  card.scrollIntoView({ behavior: "smooth", block: "center" });
  card.classList.remove("flash"); requestAnimationFrame(() => card.classList.add("flash"));
}

function onMessageClick(event) {
  const reference = event.target.closest("[data-reference]")?.dataset.reference;
  if (reference) focusCitation(reference);
}

watch(() => [props.namespace, props.token, props.apiKey], () => {
  newConversation();
  loadConversations(true);
});
onMounted(() => { resetMessages(); loadConversations(true); });
</script>

<template>
  <section class="chat-page">
    <div v-if="historyOpen" class="chat-history-backdrop" @click="historyOpen = false"></div>
    <div class="chat-shell panel">
      <aside class="chat-history" :class="{ open: historyOpen }">
        <div class="history-heading"><div><span class="panel-kicker">CONVERSATIONS</span><h3>历史对话</h3></div><button class="icon-button history-close" @click="historyOpen = false">×</button></div>
        <button class="button primary full" type="button" @click="newConversation">＋ 新建对话</button>
        <div class="history-list">
          <article v-for="item in conversations" :key="item.conversation_id" class="history-item" :class="{ active: item.conversation_id === conversationId }">
            <button type="button" @click="loadConversation(item.conversation_id)"><strong>{{ item.title }}</strong><small>{{ formatDate(item.updated_at) }} · {{ item.message_count }} 条消息</small></button>
            <button class="history-delete" type="button" title="删除对话" @click="deleteConversation(item)">×</button>
          </article>
          <div v-if="!historyLoading && !conversations.length" class="history-empty">还没有历史对话<br />发送第一条问题后会自动保存</div>
          <div v-if="historyLoading" class="history-empty">正在读取历史…</div>
        </div>
      </aside>

      <section class="conversation-panel">
        <header class="chat-header">
          <button class="icon-button history-toggle" type="button" title="历史对话" @click="historyOpen = true">☰</button>
          <div class="assistant-identity"><span class="assistant-avatar">R</span><div><h3>知识库助手</h3><p><span class="status-dot online"></span> 个人资料 + 公共资料 · 对话自动保存</p></div></div>
          <button class="icon-button" type="button" title="新建对话" @click="newConversation">＋</button>
        </header>

        <div ref="messagesEl" class="messages-scroll" @click="onMessageClick">
          <div class="messages-inner">
            <article v-for="message in messages" :key="message.id" class="message" :class="[message.role, { pending: message.pending, error: message.error }]">
              <div class="message-avatar">{{ message.role === 'user' ? '你' : 'R' }}</div>
              <div class="message-bubble"><span class="message-label">{{ message.role === 'user' ? 'YOU' : 'RAG ASSISTANT' }}</span><div class="message-content" v-html="formatAnswer(message.text, message.citations)"></div>
                <div v-if="message.welcome" class="suggestion-row"><button @click="ask('总结知识库的核心内容')">总结知识库的核心内容</button><button @click="ask('有哪些重要结论？')">有哪些重要结论？</button><button @click="ask('查找具体术语或代码')">查找具体术语或代码</button></div>
              </div>
            </article>
          </div>
        </div>

        <form class="chat-composer-wrap" @submit.prevent="ask()">
          <div class="chat-composer">
            <textarea ref="textareaEl" v-model="question" rows="1" placeholder="向个人与公共知识库提问…" @input="resizeInput" @keydown="onQuestionKeydown"></textarea>
            <div class="composer-bottom"><div class="chat-options"><select v-model="mode"><option value="hybrid">Hybrid</option><option value="bm25">BM25</option><option value="dense">Dense</option></select><select v-model="topK"><option :value="4">4 条引用</option><option :value="6">6 条引用</option><option :value="10">10 条引用</option></select></div><span class="composer-hint">Enter 发送 · Shift+Enter 换行</span><button class="send-button" :disabled="sending || !question.trim()" type="submit">↑</button></div>
          </div>
        </form>
      </section>

      <aside ref="evidenceEl" class="evidence-panel">
        <div class="evidence-heading"><span class="panel-kicker">EVIDENCE</span><h3>本轮引用</h3><p>{{ citations.length ? `当前回答引用了 ${citations.length} 条证据，点击回答中的绿色编号可定位。` : '回答后将在这里显示证据来源。' }}</p></div>
        <div v-if="citations.length" class="citation-list"><article v-for="hit in citations" :key="hit.reference" class="citation-card" :data-evidence="hit.reference"><div><span class="reference-box">{{ hit.reference }}</span><strong>{{ hit.source }}</strong></div><p>{{ hit.text }}</p><small>{{ hit.retrieval_method }} · rank {{ hit.rank }}</small></article></div>
        <div v-else class="citation-empty">等待一次有依据的回答</div>
      </aside>
    </div>
  </section>
</template>
