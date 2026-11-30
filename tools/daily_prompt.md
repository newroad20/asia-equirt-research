매일 장 마감 후 자동 실행되는 작업이야. 사람이 지켜보지 않으니 묻지 말고 끝까지 해. 주문은 절대 보내지 마.

대시보드: https://claude.ai/artifact/Ev7ZiH64CBXyhTK8qXXzXy
방금 `tools/export_dashboard.py`가 `outputs/dashboard/*.csv`를 새로 만들었어.

1. ArtifactData로 `datasets` 컬렉션을 list 해서 각 문서의 version을 확인해.
2. 아래 CSV를 하나씩 Artifact 도구로 올려 (action publish, url 위 대시보드, asset true, file_path 그 CSV):
   today, positions, picks, macro, bond_book, kill, risks, orders, macro_calls
   (파일이 없으면 건너뛰어.)
3. ArtifactData batch 한 번으로 각 `datasets/<이름>` 문서를 update 해: `source.url` = 업로드 결과의 `/_blob/...` 주소,
   `updated` = {"at": 지금 UTC ISO 시각, "by": "daily job (tools/daily.sh)"}. 각 항목에 1번에서 본 version을 if_version으로 넣어.
4. 오늘 장 한 줄 요약: `outputs/dashboard/today.csv`를 읽고, WebSearch로 "오늘 코스피 마감 이유"를 한 번 찾아봐.
   ArtifactData get으로 `files/index.html`을 읽고, `<p class="lede" id="today-note">`와 `</p>` 사이 문장만 str_replace로 바꿔
   (if_version 포함). 형식: "MM/DD: " 다음에 두 문장. 왜 움직였는지(검색 결과 기반)와 주식·금리·코인 분위기. 숫자는 쓰지 말고,
   비난·과장 없이 담담하게. 페이지의 다른 부분은 절대 바꾸지 마.
5. 마지막에 업로드한 파일 수와 요약 문장을 한 줄로 출력해.
