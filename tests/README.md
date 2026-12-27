# tests

배포한 뒤의 확인은 두 가지다.

| 대상 | 명령 | 확인하는 곳 |
|---|---|---|
| 단계별 랩 | `make lab LAB=01-basic` → `make test LAB=01-basic` | `labs/<랩>/test.sh` |
| 최종 망 | `make up` → `make deploy` → `make verify` | [ansible/playbooks/verify.yml](../ansible/playbooks/verify.yml) |

둘 다 하나라도 틀리면 0이 아닌 값으로 끝난다. 그래서 CI가 실패를 알 수 있다.
`verify`는 동작(이웃, ping, 경로)뿐 아니라 장비 설정이 `host_vars`와 같은지도 본다. 그래서
아직 통신에 영향이 없는 변경(예: OSPF hello 간격)도 바로 실패한다.
`verify`가 확인하는 항목은 [ansible/README.md](../ansible/README.md)에 있다.

## CI

`.github/workflows/ci.yml`은 PR과 `main` 푸시 때 다음을 실행한다.

- YAML 문법(yamllint), Ansible 검사(ansible-lint)
- 2노드 랩 ping, 랩 01~04의 `make test`
- 최종 망: deploy → 다시 deploy해서 `changed=0` 확인 → verify → 일부러 고장 → verify 실패 확인
  → deploy로 복구 → verify → backup
- `probe/`의 pytest

## verify가 고장을 잡는지 직접 해 보기

```bash
make up && make deploy && make verify
docker exec clab-netauto-sw1 bridge vlan del dev eth1 vid 20   # 트렁크에서 VLAN 20 제거
make verify    # 실패한다
make deploy    # 고친다
make verify    # 다시 통과한다
```
