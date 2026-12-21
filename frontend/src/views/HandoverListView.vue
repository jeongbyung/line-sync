<script setup>
import { onMounted, ref } from 'vue'
import api, { errorText } from '../api'
import EmptyState from '../components/EmptyState.vue'
import UserAvatar from '../components/UserAvatar.vue'
import { dt } from '../fmt'

const rows = ref([])
const tab = ref('all')        // all | following
const error = ref('')

async function load() {
  try {
    const params = tab.value === 'following' ? { following: 'true' } : {}
    rows.value = (await api.get('/handovers/', { params })).data
  } catch (e) { error.value = errorText(e) }
}
onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div><h1>교대 인계</h1><div class="sub">교대마다 인계서를 남기고, 다음 교대가 댓글과 좋아요로 확인해요.</div></div>
      <div class="btn-row">
        <div class="tabs">
          <button :class="{ on: tab === 'all' }" @click="tab = 'all'; load()">전체</button>
          <button :class="{ on: tab === 'following' }" @click="tab = 'following'; load()">팔로우한 사람</button>
        </div>
        <RouterLink class="btn btn-primary" to="/handovers/new">인계서 쓰기</RouterLink>
      </div>
    </div>
    <p v-if="error" class="error">{{ error }}</p>
    <div class="panel">
      <table v-if="rows.length" class="table table-hover align-middle mb-0">
        <thead><tr><th>교대</th><th>제목</th><th>작성자</th><th>AI 리포트</th><th class="num">좋아요</th><th class="num">댓글</th><th>작성</th></tr></thead>
        <tbody>
          <tr v-for="h in rows" :key="h.id" class="clickable" @click="$router.push(`/handovers/${h.id}`)">
            <td><span class="badge neutral">{{ h.shift_label }}</span></td>
            <td>{{ h.title }}</td>
            <td class="text-nowrap"><UserAvatar :username="h.author" :name="h.author_name" :size="24" /> <RouterLink :to="`/users/${h.author}`" @click.stop>{{ h.author_name }}</RouterLink></td>
            <td><span v-if="h.ai_report" class="badge" :class="h.ai_meta?.source === 'gms' ? 'info' : 'neutral'">{{ h.ai_meta?.source === 'gms' ? 'GMS' : '규칙 기반' }}</span><span v-else class="sub">없음</span></td>
            <td class="num" :style="{ color: h.liked ? 'var(--danger)' : '' }">♥ {{ h.like_count }}</td>
            <td class="num">{{ h.comment_count }}</td>
            <td>{{ dt(h.created_at) }}</td>
          </tr>
        </tbody>
      </table>
      <EmptyState v-else kind="review" :text="tab === 'following' ? '팔로우한 사람의 인계글이 없습니다.' : '아직 인계서가 없습니다.'" />
    </div>
  </div>
</template>
