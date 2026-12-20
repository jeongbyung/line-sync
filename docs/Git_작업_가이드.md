# Git 작업 가이드 (여러 컴퓨터에서 이어서 작업하기)

저장소: `https://lab.ssafy.com/kjh5647jh/13-pjt.git`
브랜치 전략: GitHub Flow (README의 'Git 운영 원칙' 참고)

## 1. 처음 올리기 (한 번만)

GitLab에 `13-pjt` 저장소를 먼저 만든 뒤, 프로젝트 폴더에서 실행합니다.

```bash
git init
git config user.email "kjh5647jh@naver.com"
git add .
git status        # .env, db.sqlite3, node_modules, 데이터 zip이 목록에 없는지 확인
git commit -m "feat: CellSync 웹 초기 구현"
git branch -M master
git remote add origin https://lab.ssafy.com/kjh5647jh/13-pjt.git
git push -u origin master
```

## 2. 기능 작업은 브랜치에서

```bash
git switch master
git pull
git switch -c feature/<기능이름>     # 예: feature/rmf-bridge
# 작업 → 테스트 통과
git add .
git commit -m "feat: <무엇을 했는지>"
git push -u origin feature/<기능이름>
```

동작을 확인한 뒤 GitLab에서 Merge Request로 `master`에 합칩니다.

## 3. 다른 컴퓨터에서 받기

```bash
git clone https://lab.ssafy.com/kjh5647jh/13-pjt.git
cd 13-pjt
git switch feature/<기능이름>         # 브랜치에서 이어서 할 때만
```

## 4. 다른 컴퓨터에서 처음 한 번 할 일

아래 파일은 git에 올리지 않으므로 컴퓨터마다 다시 만듭니다.

| 올리지 않는 것 | 다시 만드는 방법 |
| --- | --- |
| `backend/.env` (API 키) | `cp backend/.env.example backend/.env` 후 키를 직접 입력 |
| `backend/venv` | `python -m venv venv` → `pip install -r requirements.txt` |
| `backend/db.sqlite3` | `python manage.py migrate` → `python manage.py loaddata moroop_jobs pyscrew_runs community` → `python manage.py seed_demo` |
| `frontend/node_modules` | `cd frontend && npm install` |
| 원본 데이터 zip (`backend/ml/data/raw/`) | 필요 없음. fixture와 학습된 모델이 저장소에 들어 있음 |

자세한 실행 순서는 [실행_가이드.md](실행_가이드.md)를 참고하세요.

## 5. 컴퓨터를 바꿔 가며 작업할 때

- 작업 시작 전: `git pull`
- 작업 끝: `git add .` → `git commit` → `git push`
- 이걸 지키지 않으면 두 컴퓨터의 변경이 충돌합니다.
- 충돌이 나면 `git status`로 충돌 파일을 확인하고, 파일 안의 `<<<<<<<` ~ `>>>>>>>` 부분을 정리한 뒤 다시 커밋합니다. 원인은 README의 Git 운영 원칙 아래에 기록합니다.

## 6. 커밋하면 안 되는 것

- `.env` (GMS·YouTube 키)
- `db.sqlite3`, `node_modules`, `venv`, 원본 데이터 zip

`.gitignore`에 이미 들어 있지만, 커밋 전에 `git status`로 한 번 더 확인합니다.
