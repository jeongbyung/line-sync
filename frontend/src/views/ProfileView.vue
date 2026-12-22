<script setup>
// 사용자 프로필 — 팔로우(커뮤니티) + 내 관심 항목(개인화 추천 입력)
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import api, { errorText } from '../api'
import UserAvatar from '../components/UserAvatar.vue'
import { dt } from '../fmt'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const route = useRoute()
async function chooseRole(role) {
  try { await auth.chooseRole(role); await load() } catch (e) { error.value = errorText(e) }
}
const p = ref(null)
const posts = ref([])
const interests = ref([])
const classes = ref([])
const form = ref({ kind: 'part', value: 'DM-A01' })
const error = ref('')
const PARTS = ['DM-A01', 'DM-B01', 'TR-A01', 'TR-B01']
const label = (i) => (i.kind === 'defect' ? classes.value.find((c) => c.defect_class === i.value)?.class_label || i.value : i.value)

async function load() {
  error.value = ''
  try {
    p.value = (await api.get(`/users/${route.params.username}/`)).data
    posts.value = (await api.get('/handovers/', { params: { author: route.params.username } })).data
    if (!classes.value.length) classes.value = (await api.get('/defect-classes/')).data.classes
    if (p.value.is_me) interests.value = (await api.get('/me/interests/')).data
  } catch (e) { error.value = errorText(e) }
}
async function toggleFollow() {
  try {
    if (p.value.is_following) await api.delete(`/users/${p.value.username}/followers/`)
    else await api.post(`/users/${p.value.username}/followers/`)
    await load()
  } catch (e) { error.value = errorText(e) }
}
async function addInterest() {
  try { await api.post('/me/interests/', form.value); await load() } catch (e) { error.value = errorText(e) }
}
async function removeInterest(id) {
  try { await api.delete(`/me/interests/${id}/`); await load() } catch (e) { error.value = errorText(e) }
}
const options = computed(() => (form.value.kind === 'part' ? PARTS.map((v) => ({ v, l: v })) : classes.value.filter((c) => c.defect_class !== '001_control-group').map((c) => ({ v: c.defect_class, l: c.class_label }))))
watch(() => form.value.kind, () => { form.value.value = options.value[0]?.v || '' })
onMounted(load)
watch(() => route.params.username, load)
</script>

<template>
  <div class="page" v-if="p">
    <div class="page-head">
      <div class="who">
        <UserAvatar :username="p.username" :name="p.display_name" :size="56" />
        <div>
          <h1>{{ p.display_name }} <span class="sub">@{{ p.username }}</span> <span v-if="p.role_label" class="badge info">{{ p.role_label }}</span></h1>
          <div class="sub">팔로워 {{ p.followers }} · 팔로잉 {{ p.following }} · 인계글 {{ p.handover_count }}</div>
        </div>
      </div>
      <button v-if="!p.is_me" class="btn" :class="p.is_following ? 'btn-outline-secondary' : 'btn-primary'" @click="toggleFollow">
        {{ p.is_following ? '팔로우 취소' : '팔로우' }}
      </button>
    </div>
    <p v-if="error" class="error">{{ error }}</p>
    <section v-if="p.is_me && !p.role_label" class="panel mb-3">
      <h2>역할 선택</h2>
      <p class="sub">역할에 따라 쓸 수 있는 기능이 다릅니다. 한 번 고르면 관리자만 바꿀 수 있습니다.</p>
      <div class="btn-row">
        <button class="btn btn-primary" @click="chooseRole('production')">생산 관리자 (투입 계획·공급·배차)</button>
        <button class="btn btn-primary" @click="chooseRole('quality')">품질 담당자 (재검토·조치 기록)</button>
      </div>
    </section>

    <div class="grid grid-2">
      <section class="panel">
        <h2>작성한 교대 인계</h2>
        <table v-if="posts.length" class="table table-hover align-middle mb-0">
          <tbody>
            <tr v-for="h in posts" :key="h.id" class="clickable" @click="$router.push(`/handovers/${h.id}`)">
              <td><span class="badge neutral">{{ h.shift_label }}</span> {{ h.title }}</td>
              <td class="num">♥ {{ h.like_count }} · 💬 {{ h.comment_count }}</td>
              <td class="sub">{{ dt(h.created_at) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="empty">작성한 인계글이 없습니다.</p>
      </section>

      <section class="panel">
        <h2>{{ p.is_me ? '내 관심 항목' : '관심 항목' }} <span class="sub">교대 현황 추천에 가산점</span></h2>
        <template v-if="p.is_me">
          <ul class="list-unstyled mb-3">
            <li v-for="i in interests" :key="i.id" class="d-flex justify-content-between align-items-center py-1 border-bottom">
              <span><span class="badge info">{{ i.kind === 'part' ? '부품' : '불량 유형' }}</span> {{ label(i) }}</span>
              <button class="btn btn-sm btn-outline-danger" @click="removeInterest(i.id)">삭제</button>
            </li>
          </ul>
          <div class="btn-row">
            <select class="form-select" v-model="form.kind" style="width:120px"><option value="part">부품</option><option value="defect">불량 유형</option></select>
            <select class="form-select" v-model="form.value" style="flex:1"><option v-for="o in options" :key="o.v" :value="o.v">{{ o.l }}</option></select>
            <button class="btn btn-primary" @click="addInterest">추가</button>
          </div>
        </template>
        <ul v-else class="list-unstyled">
          <li v-for="i in p.interests" :key="i.kind + i.value"><span class="badge info">{{ i.kind === 'part' ? '부품' : '불량 유형' }}</span> {{ label(i) }}</li>
        </ul>
      </section>
    </div>
  </div>
</template>
