<script setup>
import { ref } from "vue";
import { apiRequest } from "../api.js";

defineProps({ apiKeyEnabled: { type: Boolean, default: false } });
const emit = defineEmits(["authenticated"]);

const username = ref("");
const password = ref("");
const apiKey = ref("");
const loading = ref(false);
const apiKeyOpen = ref(false);
const error = ref("");

async function login() {
  if (!username.value.trim() || !password.value) return;
  loading.value = true; error.value = "";
  try {
    const data = await apiRequest("/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username: username.value.trim(), password: password.value }),
    });
    emit("authenticated", { token: data.access_token, apiKey: "", user: { ...data.user, auth_method: "session" } });
  } catch (requestError) {
    error.value = requestError.status === 401 ? "用户名或密码不正确" : requestError.message;
  } finally {
    loading.value = false;
  }
}

async function useApiKey() {
  if (!apiKey.value.trim()) return;
  loading.value = true; error.value = "";
  try {
    const user = await apiRequest("/v1/auth/me", { apiKey: apiKey.value.trim() });
    emit("authenticated", { token: "", apiKey: apiKey.value.trim(), user });
  } catch (requestError) {
    error.value = requestError.status === 401 ? "服务器 API Key 不正确" : requestError.message;
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <main class="login-page">
    <section class="login-brand-panel">
      <div class="login-brand"><span class="brand-mark">R</span><span><strong>RAG</strong><small>WORKSPACE</small></span></div>
      <div><span class="eyebrow-chip">PRIVATE KNOWLEDGE SYSTEM</span><h1>让知识检索，<br />从可信身份开始。</h1><p>登录后访问文档上传、混合检索和有依据的知识库问答。账户由管理员统一创建与维护。</p></div>
      <small class="login-security-note">ARGON2 PASSWORD HASHING · REVOCABLE SESSION</small>
    </section>
    <section class="login-form-panel">
      <form class="login-card" @submit.prevent="login">
        <span class="panel-kicker">ACCOUNT ACCESS</span>
        <h2>欢迎回来</h2>
        <p>使用管理员为你创建的账户登录。</p>
        <label class="field"><span>用户名</span><input v-model="username" autocomplete="username" maxlength="64" autofocus placeholder="例如 kavin" /></label>
        <label class="field"><span>密码</span><input v-model="password" type="password" autocomplete="current-password" maxlength="256" placeholder="输入账户密码" /></label>
        <p v-if="error" class="form-error">{{ error }}</p>
        <button class="button primary full login-submit" type="submit" :disabled="loading || !username.trim() || !password">{{ loading ? '正在验证…' : '登录 →' }}</button>

        <template v-if="apiKeyEnabled">
          <button class="api-key-toggle" type="button" @click="apiKeyOpen = !apiKeyOpen">{{ apiKeyOpen ? '收起服务器管理入口' : '使用服务器 API Key 管理账户' }}</button>
          <div v-if="apiKeyOpen" class="api-key-login">
            <label class="field"><span>服务器 API Key</span><input v-model="apiKey" type="password" autocomplete="off" placeholder="RAG_SERVER_API_KEY" /></label>
            <button class="button ghost full" type="button" :disabled="loading || !apiKey.trim()" @click="useApiKey">进入管理工作台</button>
          </div>
        </template>
      </form>
    </section>
  </main>
</template>
