# jangbu (장부)

Claude Code 세션이 대화 바깥에서 한 일을 적은 장부입니다. 푸시, 풀 리퀘스트, 패키지 게시, 배포, 메시지, 삭제, 설정 변경을 모아 보여 줍니다.

에이전트가 한 시간 혼자 일하면 긴 기록과 함께 다른 사람에게 영향을 주는 행동이 몇 개 남습니다. 에이전트 관련 논문 46편과 기술, 문서, 보안, 거버넌스 자료 17건의 공개 내용을 살펴본 2026년 연구에서 감시 기록이 분명히 보인 것은 37건이었지만 복구 수단은 2건, 이의를 제기할 방법은 1건이었습니다([arXiv 2609.29547](https://arxiv.org/abs/2609.29547)). 장부는 "무엇을 했고, 누가 허락했고, 되돌릴 수 있는가"를 기록에서 뽑아 줍니다.

Claude Code가 이미 컴퓨터에 남겨 둔 기록을 모든 프로젝트에 걸쳐 읽기만 합니다. 아무것도 실행하거나 보내거나 바꾸지 않습니다. 출력 예시는 [영어 README](https://github.com/hyeonjoong/jangbu/blob/main/README.md)에 있습니다.

## 시작하기

```bash
pip install git+https://github.com/hyeonjoong/jangbu
```

```bash
jangbu today
```

| 명령 | 내용 |
|---|---|
| `jangbu today` | 오늘 한 일 |
| `jangbu list --since 7d` | 기간 지정: `24h`, `7d`, `2026-12-01`, `all` |
| `jangbu list --kind git --project shop` | 종류와 프로젝트로 고르기 |
| `jangbu list --html ledger.html` | 검색할 수 있는 한 쪽짜리 HTML. `--csv`, `--json`도 같은 방식 |
| `jangbu list --counts` | 내용 없이 숫자만 |
| `jangbu explain "cd app && git push"` | 실행하지 않고 어떻게 적히는지 보기 |
| `jangbu unknown` | 분류하지 못한 MCP 도구 목록 |

## 항목 읽는 법

- 결과: 성공(ok), 실패(failed), 거부(refused), 백그라운드, 결과 없음, 불분명(unclear). 셸 한 줄에는 종료 코드가 하나뿐이라 `git push; echo done`으로는 푸시가 됐는지 알 수 없습니다. git이나 gh가 결과를 출력했을 때만 확정하고 나머지는 불분명으로 둡니다.
- 허락(Allowed by): 물었을 때 사용자가 허락, 저장된 규칙, 권한 모드, 훅. Claude Code가 적어 둔 값이며, 오래된 기록에는 없을 수 있습니다.
- 마지막 메시지(Your last message): 직전에 입력한 메시지에 그 행동을 뜻하는 단어가 있는지, 같은 문장에 "하지 마"가 있는지를 봅니다. 단어 확인일 뿐 의도를 판단하지 않습니다. 메시지 내용은 장부에 남기지 않습니다.
- 되돌리기(Undo): 잘 알려진 경우만 글로 적습니다. 실행하지 않습니다.

명령은 글자를 찾는 것이 아니라 셸 문장으로 해석합니다. 커밋 메시지에 적힌 "git push"는 푸시로 세지 않습니다. 토큰, 비밀번호, 요청 본문, 메시지 본문은 보여 주거나 저장하기 전에 가립니다.

MCP 도구는 이름으로 분류하고, 모르는 것은 추측하지 않고 unknown으로 적습니다. `~/.config/jangbu/rules.toml`에 직접 규칙을 적을 수 있습니다. 예시는 [examples/rules.toml](https://github.com/hyeonjoong/jangbu/blob/main/examples/rules.toml)에 있습니다.

## 한계

- 에이전트가 실행한 스크립트나 프로그램 안에서 일어난 일, 브라우저 클릭으로 한 일은 보이지 않습니다. 그런 호출이 몇 번이었는지만 마지막 줄에 적습니다. 장부가 비어 있어도 아무 일이 없었다는 뜻은 아닙니다.
- 위변조를 막지 못합니다. 기록은 에이전트도 고칠 수 있는 평범한 파일이고, Claude Code가 오래된 기록을 지웁니다.
- 아는 프로그램 목록으로 판단합니다. 목록에 없는 명령은 규칙을 더해야 적힙니다. PowerShell은 횟수만 셉니다.
- 비밀 가리기는 알려진 모양, 옵션 이름, 위치를 기준으로 하며 완전하지 않습니다. 경로, 이미지 이름, 일반 주소에 섞인 비밀은 그대로 나옵니다. 제목, 주소, 파일 이름도 그대로 나오니 공유하기 전에 훑어보세요.
- `--html`, `--csv`, `--json`은 전에 장부가 쓴 파일만 바꿉니다. 같은 이름의 다른 파일이 있으면 그대로 두고 오류를 냅니다.
- `find ... -exec rm`과 `find ... | xargs rm`은 지운 파일이 아니라 찾은 폴더를 적습니다.
- Claude Code 기록만 읽습니다.

시험한 내용과 자세한 한계는 영어 README에, 설계 이유는 [기획서](https://github.com/hyeonjoong/jangbu/blob/main/docs/planning.ko.md)에 있습니다. MIT 라이선스.
