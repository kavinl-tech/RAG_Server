<script setup>
import { onMounted, ref, watch } from "vue";
import { apiRequest } from "../api.js";

const props = defineProps({
  token: { type: String, default: "" },
  apiKey: { type: String, default: "" },
  currentUser: { type: Object, required: true },
});
const emit = defineEmits(["toast", "password-changed"]);

const users = ref([]);
const loading = ref(false);
const saving = ref(false);
const newUser = ref({ username: "", display_name: "", password: "", role: "user" });
const passwordForm = ref({ current_password: "", new_password: "", confirm_password: "" });

function auth() { return { token: props.token, apiKey: props.apiKey }; }
function formatDate(value) { return value ? new Date(value).toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" }) : "—"; }

async function loadUsers() {
  if (props.currentUser.role !== "admin") return;
  loading.value = true;
  try { users.value = await apiRequest("/v1/users", auth()); }
  catch (error) { emit("toast", `读取账户失败：${error.message}`, "error"); }
  finally { loading.value = false; }
}

async function createAccount() {
  saving.value = true;
  try {
    await apiRequest("/v1/users", { ...auth(), method: "POST", body: JSON.stringify(newUser.value) });
    emit("toast", `账户 ${newUser.value.username} 已创建`, "success");
    newUser.value = { username: "", display_name: "", password: "", role: "user" };
    await loadUsers();
  } catch (error) { emit("toast", `创建失败：${error.message}`, "error"); }
  finally { saving.value = false; }
}

async function updateAccount(user, changes) {
  try {
    await apiRequest(`/v1/users/${encodeURIComponent(user.user_id)}`, { ...auth(), method: "PATCH", body: JSON.stringify(changes) });
    emit("toast", `账户 ${user.username} 已更新`, "success");
    await loadUsers();
  } catch (error) { emit("toast", `更新失败：${error.message}`, "error"); await loadUsers(); }
}

async function removeAccount(user) {
  if (!confirm(`确定永久删除账户“${user.username}”吗？`)) return;
  try {
    await apiRequest(`/v1/users/${encodeURIComponent(user.user_id)}`, { ...auth(), method: "DELETE" });
    emit("toast", `账户 ${user.username} 已删除`, "success");
    await loadUsers();
  } catch (error) { emit("toast", `删除失败：${error.message}`, "error"); }
}

async function changePassword() {
  const value = passwordForm.value;
  if (value.new_password !== value.confirm_password) { emit("toast", "两次输入的新密码不一致", "error"); return; }
  saving.value = true;
  try {
    await apiRequest("/v1/auth/change-password", { ...auth(), method: "POST", body: JSON.stringify({ current_password: value.current_password, new_password: value.new_password }) });
    passwordForm.value = { current_password: "", new_password: "", confirm_password: "" };
    emit("toast", "密码已修改，请重新登录", "success");
    emit("password-changed");
  } catch (error) { emit("toast", `修改密码失败：${error.message}`, "error"); }
  finally { saving.value = false; }
}

watch(() => props.currentUser, loadUsers);
onMounted(loadUsers);
</script>

<template>
  <section>
    <div class="section-intro split"><div><span class="panel-kicker">ACCESS CONTROL</span><h2>账户管理</h2><p>创建工作区成员，控制管理员权限与账户状态。停用账户会立即撤销其全部会话。</p></div><button class="button ghost" :disabled="loading" @click="loadUsers">{{ loading ? '刷新中…' : '刷新账户' }}</button></div>
    <div class="accounts-layout">
      <article class="panel accounts-panel">
        <div class="panel-header"><div><span class="panel-kicker">MEMBERS</span><h3>工作区成员</h3></div><span class="count-badge">{{ users.length }} 个账户</span></div>
        <div class="account-list">
          <article v-for="user in users" :key="user.user_id" class="account-row" :class="{ disabled: !user.enabled }">
            <span class="account-avatar">{{ (user.display_name || user.username).slice(0, 1).toUpperCase() }}</span>
            <div class="account-identity"><strong>{{ user.display_name }}</strong><span>@{{ user.username }} · {{ formatDate(user.created_at) }}</span></div>
            <select :value="user.role" :disabled="user.user_id === currentUser.user_id" @change="updateAccount(user, { role: $event.target.value })"><option value="user">普通用户</option><option value="admin">管理员</option></select>
            <span class="account-state" :class="{ off: !user.enabled }">{{ user.enabled ? '已启用' : '已停用' }}</span>
            <div class="account-actions"><button class="text-button" :disabled="user.user_id === currentUser.user_id" @click="updateAccount(user, { enabled: !user.enabled })">{{ user.enabled ? '停用' : '启用' }}</button><button class="text-button danger-text" :disabled="user.user_id === currentUser.user_id" @click="removeAccount(user)">删除</button></div>
          </article>
          <div v-if="!loading && !users.length" class="soft-empty">暂时没有账户</div>
        </div>
      </article>

      <aside class="accounts-side">
        <form class="panel account-form" @submit.prevent="createAccount">
          <span class="panel-kicker">ADD MEMBER</span><h3>添加账户</h3><p>用户名只允许字母、数字、点、下划线和连字符。</p>
          <label class="field"><span>用户名</span><input v-model.trim="newUser.username" required minlength="3" maxlength="32" pattern="[A-Za-z0-9_.-]+" autocomplete="off" placeholder="researcher" /></label>
          <label class="field"><span>显示名称</span><input v-model.trim="newUser.display_name" required maxlength="80" autocomplete="off" placeholder="研究成员" /></label>
          <label class="field"><span>初始密码</span><input v-model="newUser.password" required type="password" minlength="12" maxlength="256" autocomplete="new-password" placeholder="至少 12 个字符" /></label>
          <label class="field"><span>角色</span><select v-model="newUser.role"><option value="user">普通用户</option><option value="admin">管理员</option></select></label>
          <button class="button primary full" :disabled="saving" type="submit">{{ saving ? '正在创建…' : '创建账户 →' }}</button>
        </form>

        <form v-if="currentUser.auth_method === 'session'" class="panel account-form" @submit.prevent="changePassword">
          <span class="panel-kicker">MY SECURITY</span><h3>修改我的密码</h3><p>修改成功后，所有已登录会话都会失效。</p>
          <label class="field"><span>当前密码</span><input v-model="passwordForm.current_password" required type="password" autocomplete="current-password" /></label>
          <label class="field"><span>新密码</span><input v-model="passwordForm.new_password" required type="password" minlength="12" maxlength="256" autocomplete="new-password" /></label>
          <label class="field"><span>确认新密码</span><input v-model="passwordForm.confirm_password" required type="password" minlength="12" maxlength="256" autocomplete="new-password" /></label>
          <button class="button ghost full" :disabled="saving" type="submit">更新密码</button>
        </form>
      </aside>
    </div>
  </section>
</template>
