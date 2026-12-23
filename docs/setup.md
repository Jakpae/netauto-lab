# 설치 메모

12/23 기준 공식 문서를 읽고 정리했어요. 버전과 조건은 바뀔 수 있으니 설치할 때 원문을 한 번 더 확인해요.

## 윈도우 데스크톱 (주 작업 PC)

- BIOS에서 가상화(Intel VT-x 또는 AMD-V)가 켜져 있어야 해요.
- WSL 2가 필요해요. `wsl --version`으로 확인하고, Containerlab 전용 WSL 배포판은 WSL 2.4.4 이상에서 돌아가요.
- 공식 문서는 Containerlab 전용 WSL 배포판을 권장해요. 직접 설치할 땐 Ubuntu보다 Debian을 권해요.
- Docker Desktop을 쓰고 있다면 그 WSL 배포판과의 연동은 꺼요.
- Ansible도 같은 WSL 안에 설치해요.
- 원문: https://containerlab.dev/windows/

## 맥북에어 M1 (보조)

- OrbStack 같은 도구로 arm64 리눅스 VM을 만들고 그 안에 Containerlab을 설치해요.
- ARM64 이미지가 있는 FRR, Nokia SR Linux 위주로 가볍게만 써요. 메모리가 8GB라 노드 수를 적게 잡아요.
- 원문: https://containerlab.dev/macos/

## 이미지

| 이미지 | 받는 법 |
|---|---|
| FRR | `docker pull quay.io/frrouting/frr:containerlab-10.7.1` |
| Arista cEOS | arista.com 가입 후 cEOS64 tar 파일을 받아 `docker import cEOS64-lab-<버전>.tar.xz ceos:<버전>` |
| Alpine 등 리눅스 | 공개 이미지 |

- FRR 원문: https://containerlab.dev/manual/kinds/frr/
- cEOS 원문: https://containerlab.dev/manual/kinds/ceos/

## Cisco IOL을 쓰지 않는 이유

Containerlab이 Cisco IOL을 지원하지만, 이미지는 Cisco Modeling Labs(CML) 설치 파일에서 꺼내야 해요. Cisco 문서에는 그 이미지를 CML 밖에서 제대로 된 라이선스 없이 쓰는 건 금지라고 나와 있어요. 진짜 Cisco IOS 명령 연습은 CML Free나 Packet Tracer에서 따로 해요.

- https://containerlab.dev/manual/kinds/cisco_iol/
- https://developer.cisco.com/docs/modeling-labs/cml-free/
