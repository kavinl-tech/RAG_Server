<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { apiRequest } from "./api.js";
import DashboardView from "./components/DashboardView.vue";
import UploadView from "./components/UploadView.vue";
import DocumentsView from "./components/DocumentsView.vue";
import SearchView from "./components/SearchView.vue";
import ChatView from "./components/ChatView.vue";
import LoginView from "./components/LoginView.vue";
import AccountsView from "./components/AccountsView.vue";

const views = {
  dashboard: ["KNOWLEDGE OVERVIEW", "知识工作台"], upload: ["CONTENT INGESTION", "上传文档"],
  documents: ["KNOWLEDGE LIBRARY", "文档管理"], search: ["RETRIEVAL LAB", "知识检索"], chat: ["GROUNDED ASSISTANT", "RAG 问答"],
  accounts: ["ACCESS CONTROL", "账户管理"],
};
const baseNav = [["dashboard", "⌂", "概览"], ["upload", "↑", "上传文档"], ["documents", "▤", "文档管理"], ["search", "⌕", "知识检索"], ["chat", "✦", "RAG 问答"]];
const activeView = ref(location.hash.slice(1) in views ? location.hash.slice(1) : "dashboard");
const namespace = ref(localStorage.getItem("rag.namespace") || "default");
const apiKey = ref(sessionStorage.getItem("rag.apiKey") || "");
const authToken = ref(sessionStorage.getItem("rag.authToken") || "");
const currentUser = ref(null);
const authStatus = ref({ auth_enabled: false, bootstrap_required: false, api_key_enabled: false });
const authReady = ref(false);
const draftApiKey = ref(apiKey.value); const draftNamespace = ref(namespace.value);
const connection = ref("checking"); const documents = ref([]); const documentsLoading = ref(false);
const settingsOpen = ref(false); const mobileNavOpen = ref(false); const toasts = ref([]);
let toastId = 0;

const showLogin = computed(() => authReady.value && authStatus.value.auth_enabled && !currentUser.value);
const navItems = computed(() => currentUser.value?.role === "admin" ? [...baseNav, ["accounts", "♙", "账户管理"]] : baseNav);
const authOptions = computed(() => ({ apiKey: apiKey.value, token: authToken.value }));
function namespaceStorageKey() { return `rag.namespace.${currentUser.value?.user_id || 'system'}`; }
function restoreNamespace() { namespace.value = localStorage.getItem(namespaceStorageKey()) || "default"; }

function navigate(view) {
  if (!(view in views) || (view === "accounts" && currentUser.value?.role !== "admin")) return;
  activeView.value = view; location.hash = view; mobileNavOpen.value = false;
  if (view === "documents" || view === "dashboard") loadDocuments();
}
function toast(message, type = "") { const id = ++toastId; toasts.value.push({ id, message, type }); setTimeout(() => { toasts.value = toasts.value.filter((item) => item.id !== id); }, 4300); }
async function checkConnection(notify = false) {
  connection.value = "checking";
  try { const [health, ready] = await Promise.all([apiRequest("/healthz"), apiRequest("/readyz")]); if (health.status !== "ok" || ready.status !== "ready") throw new Error("服务尚未就绪"); connection.value = "online"; if (notify) toast("服务器连接正常", "success"); }
  catch (error) { connection.value = "offline"; if (notify) toast(`连接失败：${error.message}`, "error"); }
}
async function loadDocuments() {
  if (showLogin.value) return;
  documentsLoading.value = true;
  try { documents.value = await apiRequest(`/v1/documents?${new URLSearchParams({ namespace: namespace.value })}`, authOptions.value); }
  catch (error) { documents.value = []; if (error.status === 401) { if (authStatus.value.auth_enabled) clearCredentials(); else toast("请在连接设置中填写正确的服务器 API Key", "error"); } else toast(`读取文档失败：${error.message}`, "error"); }
  finally { documentsLoading.value = false; }
}
async function deleteDocument(doc) {
  if (!confirm(`确定删除“${doc.filename}”吗？相关向量和检索片段也会被删除。`)) return;
  try { await apiRequest(`/v1/documents/${encodeURIComponent(doc.document_id)}`, { ...authOptions.value, method: "DELETE" }); toast(`已删除 ${doc.filename}`, "success"); loadDocuments(); }
  catch (error) { toast(`删除失败：${error.message}`, "error"); }
}
function updateNamespace(value) { namespace.value = value.trim() || "default"; localStorage.setItem(namespaceStorageKey(), namespace.value); loadDocuments(); }
function openSettings() { draftApiKey.value = apiKey.value; draftNamespace.value = namespace.value; settingsOpen.value = true; }
function persistCredentials() {
  authToken.value ? sessionStorage.setItem("rag.authToken", authToken.value) : sessionStorage.removeItem("rag.authToken");
  apiKey.value ? sessionStorage.setItem("rag.apiKey", apiKey.value) : sessionStorage.removeItem("rag.apiKey");
}
function clearCredentials() { authToken.value = ""; apiKey.value = ""; currentUser.value = null; persistCredentials(); if (activeView.value === "accounts") navigate("dashboard"); }
async function restorePrincipal() {
  if (!authToken.value && !apiKey.value) { currentUser.value = null; return false; }
  try { currentUser.value = await apiRequest("/v1/auth/me", authOptions.value); restoreNamespace(); return true; }
  catch (_) { clearCredentials(); return false; }
}
async function authenticated(payload) {
  authToken.value = payload.token || ""; apiKey.value = payload.apiKey || ""; currentUser.value = payload.user; restoreNamespace(); persistCredentials();
  authReady.value = true; await loadDocuments(); toast(`欢迎，${payload.user.display_name}`, "success");
}
async function logout() {
  try { if (currentUser.value?.auth_method === "session") await apiRequest("/v1/auth/logout", { ...authOptions.value, method: "POST" }); } catch (_) { /* Local logout still succeeds. */ }
  clearCredentials(); toast("已退出当前会话", "success");
}
async function saveSettings() {
  apiKey.value = draftApiKey.value.trim(); persistCredentials(); updateNamespace(draftNamespace.value); settingsOpen.value = false;
  await restorePrincipal(); toast("连接设置已保存", "success"); checkConnection(); loadDocuments();
}
async function initialize() {
  await checkConnection();
  try { authStatus.value = await apiRequest("/v1/auth/status"); } catch (_) { /* Health state already explains the failure. */ }
  const restored = await restorePrincipal(); if (!restored) restoreNamespace(); authReady.value = true;
  if (activeView.value === "accounts" && currentUser.value?.role !== "admin") activeView.value = "dashboard";
  if (!showLogin.value) await loadDocuments();
}

watch(namespace, (value) => localStorage.setItem(namespaceStorageKey(), value));
onMounted(() => { initialize(); window.addEventListener("hashchange", () => { const view = location.hash.slice(1); if (view in views) navigate(view); }); });
</script>

<template>
  <div v-if="!authReady" class="boot-screen"><span class="brand-mark">R</span><p>正在初始化安全工作区…</p></div>
  <LoginView v-else-if="showLogin" :api-key-enabled="authStatus.api_key_enabled" @authenticated="authenticated" />
  <div v-else class="app-shell">
    <div v-if="mobileNavOpen" class="mobile-backdrop" @click="mobileNavOpen = false"></div>
    <aside class="sidebar" :class="{ open: mobileNavOpen }">
      <button class="brand" type="button" @click="navigate('dashboard')"><span class="brand-mark">R</span><span><strong>RAG</strong><small>WORKSPACE</small></span></button>
      <nav class="nav-list"><button v-for="item in navItems" :key="item[0]" class="nav-item" :class="{ active: activeView === item[0] }" @click="navigate(item[0])"><span>{{ item[1] }}</span>{{ item[2] }}</button></nav>
      <div class="sidebar-foot"><div class="system-card"><div><span class="status-dot" :class="connection"></span><strong>{{ connection === 'online' ? '服务运行正常' : connection === 'offline' ? '服务连接异常' : '正在检查服务' }}</strong></div><small>Hybrid retrieval engine</small></div><a href="/docs" target="_blank">API 文档 <span>↗</span></a></div>
    </aside>

    <div class="workspace">
      <header class="topbar"><button class="menu-button" @click="mobileNavOpen = true">☰</button><div class="page-heading"><p>{{ views[activeView][0] }}</p><h1>{{ views[activeView][1] }}</h1></div><div class="topbar-actions"><label class="namespace-control"><span>命名空间</span><input :value="namespace" @change="updateNamespace($event.target.value)" /></label><button class="icon-button" title="连接设置" @click="openSettings">⚙</button><span class="connection-pill"><i class="status-dot" :class="connection"></i>{{ connection === 'online' ? '已连接' : connection === 'offline' ? '未连接' : '检查中' }}</span><button v-if="currentUser" class="user-chip" type="button" @click="currentUser.role === 'admin' && navigate('accounts')"><span>{{ currentUser.display_name.slice(0, 1).toUpperCase() }}</span><span><strong>{{ currentUser.display_name }}</strong><small>{{ currentUser.role === 'admin' ? '管理员' : '普通用户' }}</small></span></button><button v-if="currentUser" class="logout-button" title="退出登录" @click="logout">退出</button></div></header>
      <main class="content" :class="{ 'chat-content': activeView === 'chat' }">
        <DashboardView v-show="activeView === 'dashboard'" :documents="documents" :namespace="namespace" :connection="connection" @navigate="navigate" />
        <UploadView v-show="activeView === 'upload'" :namespace="namespace" :api-key="apiKey" :token="authToken" :public-upload="currentUser?.auth_method !== 'session'" @update:namespace="updateNamespace" @uploaded="loadDocuments" @toast="toast" />
        <DocumentsView v-show="activeView === 'documents'" :documents="documents" :loading="documentsLoading" @refresh="loadDocuments" @delete="deleteDocument" @navigate="navigate" />
        <SearchView v-show="activeView === 'search'" :namespace="namespace" :api-key="apiKey" :token="authToken" @toast="toast" />
        <ChatView v-show="activeView === 'chat'" :namespace="namespace" :api-key="apiKey" :token="authToken" @toast="toast" />
        <AccountsView v-if="activeView === 'accounts' && currentUser?.role === 'admin'" :current-user="currentUser" :api-key="apiKey" :token="authToken" @toast="toast" @password-changed="clearCredentials" />
      </main>
    </div>

    <div v-if="settingsOpen" class="drawer-backdrop" @click="settingsOpen = false"></div>
    <aside class="settings-drawer" :class="{ open: settingsOpen }"><div class="drawer-header"><div><span class="panel-kicker">CONNECTION</span><h2>连接设置</h2></div><button class="icon-button" @click="settingsOpen = false">×</button></div><p>账户登录是日常使用入口；服务器 API Key 保留给部署初始化、脚本和 Swagger 调试，仅保存在本次浏览器会话中。</p><label class="field"><span>服务器 API Key</span><input v-model="draftApiKey" type="password" autocomplete="off" placeholder="日常账户登录可留空" /></label><label class="field"><span>默认命名空间</span><input v-model="draftNamespace" maxlength="128" /></label><div class="connection-check"><span class="status-dot" :class="connection"></span><div><strong>{{ connection === 'online' ? '连接正常' : connection === 'offline' ? '无法连接服务' : '正在检查连接' }}</strong><small>/healthz · /readyz</small></div></div><div class="drawer-actions"><button class="button ghost" @click="checkConnection(true)">测试连接</button><button class="button primary" @click="saveSettings">保存设置</button></div></aside>
    <div class="toast-region"><div v-for="item in toasts" :key="item.id" class="toast" :class="item.type">{{ item.message }}</div></div>
  </div>
</template>
