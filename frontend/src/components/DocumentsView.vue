<script setup>
import { computed, ref } from "vue";

const props = defineProps({ documents: { type: Array, default: () => [] }, loading: Boolean });
const emit = defineEmits(["refresh", "delete", "navigate"]);
const filter = ref("");
const filtered = computed(() => props.documents.filter((doc) => doc.filename.toLowerCase().includes(filter.value.trim().toLowerCase())));

function extension(name) { return name.includes(".") ? name.split(".").pop().slice(0, 5).toUpperCase() : "FILE"; }
function formatDate(value) {
  if (!value) return "—"; const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(date);
}
</script>

<template>
  <section>
    <div class="section-intro split"><div><span class="panel-kicker">LIBRARY</span><h2>文档管理</h2><p>查看资料、分块数量和索引状态，删除文档时会同步重建检索索引。</p></div><button class="button primary" @click="emit('navigate', 'upload')">＋ 上传文档</button></div>
    <article class="panel library-panel">
      <div class="toolbar"><label class="search-field"><span>⌕</span><input v-model="filter" placeholder="按文件名筛选…" /></label><button class="button ghost small" :disabled="loading" @click="emit('refresh')">{{ loading ? '刷新中…' : '刷新' }}</button></div>
      <div v-if="filtered.length" class="table-wrap">
        <table><thead><tr><th>文档</th><th>范围</th><th>命名空间</th><th>片段</th><th>状态</th><th>上传时间</th><th></th></tr></thead>
          <tbody><tr v-for="doc in filtered" :key="doc.document_id">
            <td><div class="document-name"><span class="file-badge">{{ extension(doc.filename) }}</span><div class="truncate"><strong>{{ doc.filename }}</strong><small>{{ doc.document_id }}</small></div></div></td>
            <td><span class="scope-tag" :class="doc.scope">{{ doc.scope === 'public' ? '公共' : '我的' }}</span></td><td><span class="namespace-tag">{{ doc.namespace }}</span></td><td>{{ doc.chunk_count || 0 }}</td><td><span class="state-tag">{{ doc.status || 'indexed' }}</span></td><td>{{ formatDate(doc.created_at) }}</td>
            <td><button v-if="doc.can_delete" class="text-button danger-text" @click="emit('delete', doc)">删除</button><span v-else class="protected-label">只读</span></td>
          </tr></tbody>
        </table>
      </div>
      <div v-else class="empty-state"><span>▤</span><h3>{{ filter ? '没有匹配的文档' : '当前命名空间还没有文档' }}</h3><p>{{ filter ? '请尝试其他文件名。' : '上传资料后，它们会显示在这里。' }}</p><button v-if="!filter" class="button primary" @click="emit('navigate', 'upload')">上传文档</button></div>
    </article>
  </section>
</template>
