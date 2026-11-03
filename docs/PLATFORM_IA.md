# SAAET Platform — Information Architecture (IA)

English labels aligned with primary navigation (Home, About, Submit, Contact) and the v1 IA tree structure.

---

## Overview

| Role  | Entry | Primary nav (logged-in header) |
|-------|--------|--------------------------------|
| **User**  | `/` | Home · About · Submit · Contact |
| **Admin** | `/admin` | Home · Task · User · Notifications |

---

## User IA (v1 core)

```mermaid
flowchart TB
  U[User]

  U --> L[Landing]
  U --> AU[Auth]
  U --> S[Submit]

  L --> H[Home]
  L --> G[Guide]

  H --> SO[Service Overview<br/>/guide/service]
  H --> SG[Submit Guide<br/>/guide/submit]

  G --> SR[Status & Result<br/>/guide/result]

  AU --> LI[Login]
  LI --> FP[Find ID / Password<br/>/find/id · /find/password]
  LI --> SU[Sign Up<br/>/signup]

  S --> SF[Submit Form]
  SF --> SD[Submit Details<br/>/submit/details]
  SF --> FU[File Upload<br/>/submit/upload]
  SF --> EC[Evaluation Criteria<br/>/submit/parameters]
  SF --> RV[Review Submission<br/>confirm modal]

  style U fill:#111,color:#fff
  style L fill:#e8e8e8
  style S fill:#e8e8e8
  style AU fill:#fff,stroke:#2563eb,stroke-width:2px
```

### Landing

| Screen | Label (EN) | Route | Notes |
|--------|------------|-------|-------|
| Initial screen | **Home** | `/` | Hero, entry to platform |
| — | **About** | `/about` | Platform / team info |
| — | **Contact** | `/contact` | Inquiry |
| Service intro | **Service Overview** | `/guide/service` | How the service works |
| How to submit | **Submit Guide** | `/guide/submit` | Step-by-step submission |
| Outcomes | **Status & Result** | `/guide/result` | Status and result guide |

### Auth (guest)

| Screen | Label (EN) | Route |
|--------|------------|-------|
| Sign in | **Login** | `/login` |
| Account recovery | **Find ID** | `/find/id` → `/find/id/result` |
| Password recovery | **Find Password** | `/find/password` → `/change/password` |
| Registration | **Sign Up** | `/signup` → `/signup/success` \| `/signup/failure` |

### Submit (auth required)

| Step | Label (EN) | Route |
|------|------------|-------|
| Overview | **Submit Guide** | `/submit/guide` |
| 1 | **Submit Details** | `/submit/details` |
| 2 | **File Upload** | `/submit/upload` |
| 3 | **Evaluation Criteria** | `/submit/parameters` |
| — | **Review Submission** | Confirm on last step |

**Header shortcut (logged in):** Submit dropdown → Submit Guide, Submit Files (`/submit/details`).

---

## Admin IA (v1 core)

```mermaid
flowchart TB
  A[Admin]

  A --> AL[Landing]
  A --> AA[Auth]
  A --> T[Operations]

  AL --> AH[Home<br/>/admin]

  AA --> AD[Admin Login<br/>/admin/login]

  T --> TL[Task List<br/>/admin/task]
  T --> TD[Task Details<br/>/admin/submit/:submitNum]
  T --> RE[Reports & Errors<br/>/admin/submit/report/:submitNum]

  style A fill:#111,color:#fff
  style AL fill:#fff,stroke:#2563eb,stroke-width:2px
  style AA fill:#fff,stroke:#2563eb,stroke-width:2px
  style T fill:#e8e8e8,stroke:#2563eb,stroke-width:2px
```

### Landing

| Screen | Label (EN) | Route |
|--------|------------|-------|
| Dashboard | **Home** | `/admin` |

### Auth

| Screen | Label (EN) | Route |
|--------|------------|-------|
| Sign in | **Admin Login** | `/admin/login` |

### Operations (Task)

| Screen | Label (EN) | Route |
|--------|------------|-------|
| List | **Task List** | `/admin/task` |
| Detail | **Task Details** | `/admin/submit/:submitNum` |
| Report / errors | **Reports & Errors** | `/admin/submit/report/:submitNum` |

---

## Extended IA (current implementation)

Sections beyond the v1 diagram, mapped to existing routes.

### User — account & submissions

```mermaid
flowchart LR
  MP[My Page<br/>/mypage]
  MP --> CP[Change Password<br/>/mypage/password]
  MP --> Q[Delete Account<br/>/mypage/quit]

  SL[My Submissions<br/>/submit/list]
  SL --> SDV[Submission Detail<br/>/submit/:submitNum]
  SDV --> REP[Analysis Report<br/>/submit/report/:submitNum]

  NT[Notifications<br/>/notification]
```

| Area | Label (EN) | Route |
|------|------------|-------|
| Account | **My Page** | `/mypage` |
| Security | **Change Password** | `/mypage/password` |
| Account | **Delete Account** | `/mypage/quit` |
| History | **My Submissions** | `/submit/list` |
| Detail | **Submission Detail** | `/submit/:submitNum` |
| Report | **Analysis Report** | `/submit/report/:submitNum` |
| Alerts | **Notifications** | `/notification` |

### Admin — users & alerts

| Screen | Label (EN) | Route |
|--------|------------|-------|
| Members | **User Management** | `/admin/user` |
| Profile | **User Detail** | `/admin/user/detail/:userId` |
| Pending | **Pending User Detail** | `/admin/user/pending/detail/:userId` |
| Broadcast | **Total Notifications** | `/admin/total/alarm` |
| Inbox | **Notifications** | `/admin/notification` |

---

## Suggested primary navigation (English)

### User (public header)

```
Home | About | Submit ▾ | Contact          [Login]  or  [User ▾] [Submissions] [Alerts]
                              ├ Submit Guide
                              └ Submit Files
```

### Admin (header)

```
Home | Task | User | Notifications          [Admin ▾] [Alerts]
```

---

## Label mapping (KO v1 → EN)

| v1 (KO) | EN (recommended) |
|---------|------------------|
| 랜딩 | Landing → **Home** / **About** / **Contact** |
| 초기 화면 | **Home** |
| 서비스 개요 | **Service Overview** |
| 제출 가이드 | **Submit Guide** |
| 상태 및 결과 | **Status & Result** |
| 로그인 | **Login** |
| 아이디·비밀번호 찾기 | **Find ID / Password** |
| 회원가입 | **Sign Up** |
| 제출 | **Submit** |
| 사용자 제출 양식 | **Submit Form** (Details → Upload → Criteria) |
| 파일 업로드 | **File Upload** |
| 제출 상세 | **Submit Details** |
| 제출 검토 | **Review Submission** |
| 작업 | **Task** / **Operations** |
| 작업 리스트 | **Task List** |
| 작업 상세 | **Task Details** |
| 리포트·오류 | **Reports & Errors** |
| 로그인 (관리자) | **Admin Login** |

---

## Access control summary

| Area | Guest | User (logged in) | Admin |
|------|-------|------------------|-------|
| Landing (Home, About, Guide, Contact) | ✓ | ✓ | — |
| Auth (Login, Find, Sign Up) | ✓ | redirect if logged in | — |
| Submit flow | — | ✓ | — |
| My Page / list / report | — | ✓ | — |
| Admin area | — | — | ✓ (after Admin Login) |
