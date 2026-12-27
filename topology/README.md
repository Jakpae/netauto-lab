# topology

`lab.clab.yml`은 최종 망의 빈 장비다. Containerlab 이름은 `netauto`다.

- 장비 9대: 라우터 r1~r3, 스위치 sw1·sw2, PC h1~h4. 모두 같은 FRR 이미지를 쓴다.
- 링크만 연결하고 주소, VLAN, 라우팅은 넣지 않는다. 설정은 `make deploy`가 넣는다.
- 라우터는 `bgpd`, `ospfd`를 켜고, 스위치와 PC는 리눅스 기능만 쓴다.

연결과 주소는 [docs/design.md](../docs/design.md)에 있다.

```bash
make up     # 띄우기. PC를 껐다 켠 뒤에도 이 명령을 쓴다
make down   # 내리고 장비 설정 삭제
```

PC를 껐다 켜면 가상 링크가 사라진다. `make up`으로 다시 띄운 뒤 `make deploy`를 한다.
