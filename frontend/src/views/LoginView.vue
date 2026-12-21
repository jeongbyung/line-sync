<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { errorText } from '../api'
import { BRAND_LOGO, HERO } from '../assets'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const router = useRouter()
const username = ref('')
const password = ref('')
const error = ref('')

async function submit() {
  error.value = ''
  try {
    await auth.login(username.value, password.value)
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
        <h1>로그인</h1>
        <p class="lead-sub">CellSync 작업 공간에 접속합니다.</p>
        <label>아이디</label>
        <input class="form-control" v-model="username" autocomplete="username" />
        <label>비밀번호</label>
        <input class="form-control" v-model="password" type="password" autocomplete="current-password" />
        <p v-if="error" class="error">{{ error }}</p>
        <button class="btn btn-primary w-100 mt-4 py-2" type="submit">로그인</button>
        <p class="sub center">계정이 없나요? <RouterLink to="/signup">회원가입</RouterLink></p>
      </form>
    </div>
  </div>
</template>

