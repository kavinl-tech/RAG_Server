<script setup>
import { ref } from "vue";
import { apiRequest } from "../api.js";

const props = defineProps({ namespace: { type: String, required: true }, apiKey: { type: String, default: "" }, token: { type: String, default: "" } });
const emit = defineEmits(["toast"]);
const query = ref(""); const mode = ref("hybrid"); const topK = ref(6); const candidateK = ref(40); const filters = ref("{}");
const loading = ref(false); const searched = ref(false); const hits = ref([]); const summary = ref("输入问题以探索知识库");

async function search() {
  if (!query.value.trim()) return;
  let parsed;
  try { parsed = JSON.parse(filters.value || "{}"); if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") throw new Error("必须是 JSON 对象"); }
  catch (error) { emit("toast", `过滤条件格式错误：${error.message}`, "error"); return; }
  loading.value = true; searched.value = true; summary.value = "正在召回候选片段…";
  try {
    const data = await apiRequest("/v1/search", { apiKey: props.apiKey, token: props.token, method: "POST", body: JSON.stringify({ query: query.value.trim(), namespace: props.namespace, mode: mode.value, top_k: Number(topK.value), candidate_k: Number(candidateK.value), filters: parsed }) });
    hits.value = data.hits; summary.value = `在“${data.namespace}”中找到 ${data.hits.length} 条结果`;
  } catch (error) { hits.value = []; summary.value = "检索失败"; emit("toast", `检索失败：${error.message}`, "error"); }
  finally { loading.value = false; }
}
</script>

<template>
  <section>
    <div class="section-intro"><div><span class="panel-kicker">RETRIEVAL LAB</span><h2>知识检索</h2><p>在当前命名空间内检索你的个人资料与系统公共资料，对比 BM25、稠密向量与混合召回。</p></div></div>
    <div class="search-layout">
      <aside class="panel search-controls"><form @submit.prevent="search">
        <label class="field"><span>检索问题</span><textarea v-model="query" rows="5" placeholder="输入关键词或自然语言问题…"></textarea></label>
        <fieldset class="field"><legend>检索模式</legend><div class="segmented"><label v-for="item in ['bm25','dense','hybrid']" :key="item"><input v-model="mode" type="radio" :value="item" /><span>{{ item === 'bm25' ? 'BM25' : item === 'dense' ? 'Dense' : 'Hybrid' }}</span></label></div></fieldset>
        <div class="two-fields"><label class="field"><span>返回数量</span><input v-model="topK" type="number" min="1" max="100" /></label><label class="field"><span>候选数量</span><input v-model="candidateK" type="number" min="1" max="1000" /></label></div>
        <details class="advanced-options"><summary>高级过滤</summary><label class="field"><span>过滤条件（JSON）</span><textarea v-model="filters" rows="5" spellcheck="false"></textarea></label></details>
        <button class="button primary full" :disabled="loading" type="submit">{{ loading ? '检索中…' : '开始检索 ⌕' }}</button>
      </form></aside>
      <div class="results-area"><div class="results-header"><div><h3>检索结果</h3><p>{{ summary }}</p></div><span class="mode-badge">{{ mode.toUpperCase() }}</span></div>
        <div class="results-list">
          <div v-if="loading" v-for="n in 3" :key="n" class="loading-card"></div>
          <article v-else v-for="hit in hits" :key="hit.chunk_id" class="result-card"><div class="result-top"><div class="result-ref"><span class="reference-box">{{ hit.reference }}</span><span class="source-name">{{ hit.source }}</span></div><span class="score-box">score {{ Number(hit.score || 0).toFixed(4) }}</span></div><p class="result-text">{{ hit.text }}</p><div class="result-foot"><span class="meta-chip">{{ hit.retrieval_method }}</span><span class="meta-chip">rank {{ hit.rank }}</span><span v-for="(value,key) in hit.metadata" :key="key" class="meta-chip">{{ key }}: {{ value }}</span></div></article>
          <div v-if="!loading && !hits.length" class="empty-canvas"><div class="radar-icon">{{ searched ? '∅' : '⌕' }}</div><h3>{{ searched ? '没有找到相关证据' : '从知识库中定位证据' }}</h3><p>{{ searched ? '尝试切换检索模式、移除过滤条件或换一种问题表述。' : '结果会展示相关度、召回方式、来源位置和完整文本片段。' }}</p></div>
        </div>
      </div>
    </div>
  </section>
</template>
