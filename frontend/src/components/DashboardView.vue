<script setup>
import { computed } from "vue";

const props = defineProps({
  documents: { type: Array, default: () => [] },
  namespace: { type: String, required: true },
  connection: { type: String, default: "checking" },
});
const emit = defineEmits(["navigate"]);

const chunkCount = computed(() => props.documents.reduce((sum, doc) => sum + Number(doc.chunk_count || 0), 0));
const recent = computed(() => props.documents.slice(0, 4));

function extension(filename) {
  const suffix = filename?.split(".").pop();
  return suffix && suffix !== filename ? suffix.slice(0, 5).toUpperCase() : "FILE";
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(date);
}
</script>

<template>
  <section class="dashboard-view">
    <div class="hero-panel">
      <div class="hero-copy">
        <span class="eyebrow-chip">SEMANTIC + LEXICAL</span>
        <h2>让每一份资料都<br />成为可追溯的答案。</h2>
        <p>上传异构文档，通过语义分块、BM25 与 FAISS 混合检索，在统一工作台中搜索、提问并核对来源。</p>
        <div class="hero-actions">
          <button class="button primary" type="button" @click="emit('navigate', 'upload')">上传第一份文档 <span>→</span></button>
          <button class="button ghost inverse" type="button" @click="emit('navigate', 'chat')">开始提问</button>
        </div>
      </div>
      <div class="pipeline-visual" aria-label="RAG 处理流程">
        <div class="pipeline-ring ring-one"></div><div class="pipeline-ring ring-two"></div>
        <div class="pipeline-core"><strong>R</strong><small>RAG</small></div>
        <div class="pipeline-node node-a"><b>01</b><span>内容解析</span></div>
        <div class="pipeline-node node-b"><b>02</b><span>语义分块</span></div>
        <div class="pipeline-node node-c"><b>03</b><span>混合检索</span></div>
        <div class="pipeline-node node-d"><b>04</b><span>依据生成</span></div>
      </div>
    </div>

    <div class="stats-grid">
      <article class="stat-card accent-yellow"><span>当前文档</span><strong>{{ documents.length }}</strong><small>命名空间：{{ namespace }}</small></article>
      <article class="stat-card accent-lime"><span>知识片段</span><strong>{{ chunkCount }}</strong><small>语义切分后的可检索单元</small></article>
      <article class="stat-card accent-coral"><span>检索策略</span><strong>Hybrid</strong><small>BM25 + FAISS + RRF</small></article>
      <article class="stat-card accent-blue"><span>服务状态</span><strong>{{ connection === 'online' ? 'Ready' : connection === 'offline' ? 'Offline' : 'Checking' }}</strong><small>API 与索引服务</small></article>
    </div>

    <div class="dashboard-lower">
      <article class="panel recent-panel">
        <div class="panel-header"><div><span class="panel-kicker">LIBRARY</span><h3>最近文档</h3></div><button class="text-button" @click="emit('navigate', 'documents')">查看全部 →</button></div>
        <div v-if="recent.length" class="recent-list">
          <div v-for="doc in recent" :key="doc.document_id" class="recent-item">
            <span class="file-badge">{{ extension(doc.filename) }}</span>
            <div class="truncate"><strong>{{ doc.filename }}</strong><small>{{ formatDate(doc.created_at) }}</small></div>
            <span class="chunk-pill">{{ doc.chunk_count || 0 }} chunks</span>
          </div>
        </div>
        <div v-else class="soft-empty">当前命名空间还没有文档</div>
      </article>
      <article class="panel guide-panel">
        <div class="panel-header"><div><span class="panel-kicker">QUICK START</span><h3>三步开始</h3></div></div>
        <ol class="step-list">
          <li><span>1</span><div><strong>上传资料</strong><small>支持文档、代码仓库、表格和图片</small></div></li>
          <li><span>2</span><div><strong>选择检索方式</strong><small>关键词、向量语义或混合检索</small></div></li>
          <li><span>3</span><div><strong>核对引用</strong><small>每条回答都附带来源片段</small></div></li>
        </ol>
      </article>
    </div>
  </section>
</template>
