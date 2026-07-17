<script setup>
import { computed, ref } from "vue";
import { uploadRequest } from "../api.js";

const props = defineProps({ namespace: { type: String, required: true }, apiKey: { type: String, default: "" }, token: { type: String, default: "" }, publicUpload: { type: Boolean, default: false } });
const emit = defineEmits(["update:namespace", "uploaded", "toast"]);

const files = ref([]);
const metadata = ref("{}");
const dragActive = ref(false);
const uploading = ref(false);
const progress = ref(0);
const fileInput = ref(null);
const hasFiles = computed(() => files.value.length > 0);

function addFiles(fileList) {
  const existing = new Set(files.value.map((file) => `${file.name}:${file.size}:${file.lastModified}`));
  for (const file of fileList) {
    const key = `${file.name}:${file.size}:${file.lastModified}`;
    if (!existing.has(key)) { files.value.push(file); existing.add(key); }
  }
}

function chooseFiles() { fileInput.value?.click(); }
function onFileChange(event) { addFiles(event.target.files); event.target.value = ""; }
function onDrop(event) { dragActive.value = false; addFiles(event.dataTransfer.files); }
function formatBytes(bytes) {
  const units = ["B", "KB", "MB", "GB"]; let value = bytes; let index = 0;
  while (value >= 1024 && index < units.length - 1) { value /= 1024; index += 1; }
  return `${value.toFixed(index ? 1 : 0)} ${units[index]}`;
}
function extension(name) { return name.includes(".") ? name.split(".").pop().slice(0, 5).toUpperCase() : "FILE"; }

async function upload() {
  let parsed;
  try {
    parsed = JSON.parse(metadata.value || "{}");
    if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") throw new Error("必须是 JSON 对象");
  } catch (error) {
    emit("toast", `元数据格式错误：${error.message}`, "error"); return;
  }
  uploading.value = true; progress.value = 0;
  try {
    const data = await uploadRequest({ files: files.value, namespace: props.namespace, metadata: parsed, apiKey: props.apiKey, token: props.token, onProgress: (value) => { progress.value = value; } });
    const failures = (data.items || []).filter((item) => item.error);
    const success = (data.items || []).filter((item) => !item.error);
    if (success.length) emit("toast", `成功处理 ${success.length} 个文件`, "success");
    failures.forEach((item) => emit("toast", `${item.filename}：${item.error}`, "error"));
    files.value = failures.length ? files.value.filter((file) => failures.some((item) => item.filename === file.name)) : [];
    emit("uploaded");
  } catch (error) {
    emit("toast", `上传失败：${error.message}`, "error");
  } finally {
    uploading.value = false;
  }
}
</script>

<template>
  <section>
    <div class="section-intro"><div><span class="panel-kicker">INGESTION</span><h2>上传并建立索引</h2><p>文件会经过内容解析、语义分块和向量化后写入{{ publicUpload ? '系统公共知识库' : '你的个人知识库' }}；命名空间仅在该范围内生效。</p></div><span class="scope-banner" :class="{ public: publicUpload }">{{ publicUpload ? 'API Key · 公共资料' : '账户 · 个人资料' }}</span></div>
    <div class="upload-layout">
      <article class="panel upload-main">
        <div class="dropzone" :class="{ dragging: dragActive }" tabindex="0" @click="chooseFiles" @keydown.enter="chooseFiles" @dragenter.prevent="dragActive = true" @dragover.prevent="dragActive = true" @dragleave.prevent="dragActive = false" @drop.prevent="onDrop">
          <input ref="fileInput" hidden type="file" multiple @change="onFileChange" />
          <div class="drop-icon">↑</div><h3>将文件拖放到这里</h3><p>或者 <button class="inline-action" type="button" @click.stop="chooseFiles">浏览本地文件</button></p>
          <small>支持 PDF、Markdown、HTML、邮件、代码仓库、表格和图片</small>
        </div>
        <div v-if="files.length" class="file-queue">
          <div v-for="(file, index) in files" :key="`${file.name}:${file.lastModified}`" class="queue-item">
            <span class="file-badge">{{ extension(file.name) }}</span><div class="truncate"><strong>{{ file.name }}</strong><small>{{ formatBytes(file.size) }}</small></div>
            <button class="icon-plain danger" type="button" @click="files.splice(index, 1)">×</button>
          </div>
        </div>
        <div v-if="uploading" class="progress-wrap"><div><span>{{ progress < 95 ? '正在上传…' : '正在解析、分块并生成向量…' }}</span><b>{{ progress }}%</b></div><div class="progress-track"><i :style="{ width: `${progress}%` }"></i></div></div>
        <div class="form-actions"><button class="button ghost" :disabled="!hasFiles || uploading" @click="files = []">清空列表</button><button class="button primary" :disabled="!hasFiles || uploading" @click="upload">{{ uploading ? '处理中…' : '开始上传 →' }}</button></div>
      </article>
      <aside class="panel upload-options">
        <div class="panel-header"><div><span class="panel-kicker">OPTIONS</span><h3>上传选项</h3></div></div>
        <label class="field"><span>命名空间</span><input :value="namespace" maxlength="128" @change="emit('update:namespace', $event.target.value)" /></label>
        <label class="field"><span>元数据（JSON）</span><textarea v-model="metadata" rows="8" spellcheck="false"></textarea><small>可用于按项目、部门、可见性等条件过滤检索。</small></label>
        <div class="format-note"><strong>支持格式</strong><p>PDF · MD · HTML · EML · ZIP · CSV · TSV · XLSX · CODE · PNG/JPEG/WebP</p></div>
      </aside>
    </div>
  </section>
</template>
