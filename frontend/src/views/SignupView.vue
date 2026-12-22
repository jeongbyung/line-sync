<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { errorText } from '../api'
import { BRAND_LOGO, HERO } from '../assets'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const router = useRouter()
const form = ref({ username: '', display_name: '', password: '', role: '' })
const error = ref('')

async function submit() {
  error.value = ''
  try {
    await auth.signup(form.value)
    router.push('/')
  } catch (e) {
    error.value = errorText(e)
  }
}
</script>

<template>
  <div class="auth-split">
    <section class="auth-hero" :style="{ '--hero': `url(${HERO})` }">
      <img :src="BRAND_LOGO" alt="CellSync" />
      <div>
        <h2>공급부터 조립까지<br />하나의 화면으로.</h2>
        <p>AMR 부품 공급, 도어 모듈 체결, 교대 인계를 한 셀 단위로 묶어 관제합니다.</p>
      </div>
      <small>배경: 생성형 AI 컨셉 이미지 (실제 공장·시뮬레이션 화면 아님)</small>
    </section>
    <div class="auth-form">
    <form @submit.prevent="submit">
      <h1>회원가입</h1>
      <p class="lead-sub">시연 계정과 별개로 새 계정을 만듭니다.</p>
      <label>아이디</label>
      <input class="form-control" v-model="form.username" />
      <label>이름 (화면 표시)</label>
      <input class="form-control" v-model="form.display_name" placeholder="예: 김정훈" />
      <label for="role">역할</label>
      <select id="role" class="form-select" v-model="form.role" required>
        <option value="" disabled>역할을 선택하세요</option>
        <option value="production">생산 관리자 (투입 계획·공급·배차)</option>
        <option value="quality">품질 담당자 (재검토·조치 기록)</option>
      </select>
      <label>비밀번호 (6자 이상)</label>
      <input class="form-control" v-model="form.password" type="password" />
      <p v-if="error" class="error">{{ error }}</p>
      <button class="btn btn-primary w-100 mt-4 py-2" type="submit">가입하기</button>
      <p class="sub center"><RouterLink to="/login">로그인으로 돌아가기</RouterLink></p>
    </form>
    </div>
  </div>
</template>

