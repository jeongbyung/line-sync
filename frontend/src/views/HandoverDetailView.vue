<script setup>
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api, { errorText } from '../api'
import AiReport from '../components/AiReport.vue'
import UserAvatar from '../components/UserAvatar.vue'
import { useAuthStore } from '../stores/auth'
import { dt } from '../fmt'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const h = ref(null)
const comment = ref('')
const error = ref('')

async function load() {
  try { h.value = (await api.get(`/handovers/${route.params.id}/`)).data } catch (e) { error.value = errorText(e) }
}

async function addComment() {
  if (!comment.value.trim()) return
  try {
    await api.post(`/handovers/${h.value.id}/comments/`, { content: comment.value })
    comment.value = ''
    await load()
  } catch (e) { error.value = errorText(e) }
}

async function toggleLike() {
  try {
    const { data } = h.value.liked ? await api.delete(`/handovers/${h.value.id}/likes/`) : await api.post(`/handovers/${h.value.id}/likes/`)
    h.value.liked = data.liked
    h.value.like_count = data.like_count
  } catch (e) { error.value = errorText(e) }
}

async function removeComment(id) {
  try { await api.delete(`/handovers/${h.value.id}/comments/${id}/`); await load() } catch (e) { error.value = errorText(e) }
}

async function remove() {
  if (!confirm('이 인계서를 삭제할까요?')) return
  try { await api.delete(`/handovers/${h.value.id}/`); router.push('/handovers') } catch (e) { error.value = errorText(e) }
}

onMounted(load)
</script>

<template>
  <div class="page" v-if="h">
    <div class="page-head">
      <div>
        <div class="sub"><RouterLink to="/handovers">교대 인계</RouterLink> / {{ h.shift_label }}</div>
        <h1>{{ h.title }}</h1>
        <div class="sub"><UserAvatar :username="h.author" :name="h.author_name" :size="22" /> <RouterLink :to="`/users/${h.author}`">{{ h.author_name }}</RouterLink> · {{ dt(h.created_at) }}</div>
      </div>
      <div class="btn-row">
        <button class="btn btn-outline-secondary like-btn" :class="{ on: h.liked }" @click="toggleLike">♥ 확인했어요 {{ h.like_count }}</button>
        <button v-if="auth.user?.username === h.author" class="btn btn-outline-danger" @click="remove">삭제</button>
      </div>
    </div>
    <p v-if="error" class="error">{{ error }}</p>

    <div class="grid grid-2">
      <section class="panel">
        <h2>AI 인계 리포트 <span v-if="h.ai_meta?.source" class="sub">{{ h.ai_meta.source === 'gms' ? 'GMS' : '규칙 기반' }} · 프롬프트 {{ h.ai_meta.prompt_version }}</span></h2>
        <AiReport v-if="h.ai_report" :report="h.ai_report" />
        <p v-else class="empty">AI 리포트 없이 저장된 인계서입니다.</p>
      </section>
      <div class="grid">
        <section class="panel">
          <h2>작성자 메모</h2>
          <p style="white-space:pre-wrap;margin:0">{{ h.memo || '-' }}</p>
        </section>
        <section class="panel">
          <h2>확인 댓글 {{ h.comments.length }}</h2>
          <ul class="comments"><li v-for="c in h.comments" :key="c.id">{{ c.content }}<div class="sub"><RouterLink :to="`/users/${c.author}`">{{ c.author }}</RouterLink> · {{ dt(c.created_at) }}
            <button v-if="auth.user?.username === c.author" class="btn btn-link btn-sm p-0 ms-2 text-danger" @click="removeComment(c.id)">삭제</button></div></li></ul>
          <div class="btn-row" style="margin-top:10px">
            <input class="form-control" v-model="comment" placeholder="확인 내용을 남기세요" style="flex:1" @keyup.enter="addComment" />
            <button class="btn btn-primary" @click="addComment">등록</button>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.comments { list-style: none; padding: 0; margin: 0; }
.comments li { padding: 10px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
</style>
