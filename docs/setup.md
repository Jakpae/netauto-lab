# 설치 메모

버전과 조건은 바뀔 수 있으니 설치할 때 원문을 한 번 더 확인한다.

## 윈도우 데스크톱 (주 작업 PC)

- BIOS에서 가상화(Intel VT-x 또는 AMD-V)가 켜져 있어야 한다.
- WSL 2가 필요하다. `wsl --version`으로 확인한다. Containerlab 전용 WSL 배포판은 WSL 2.4.4 이상에서 돌아간다.
- 공식 문서는 Containerlab 전용 WSL 배포판을 권장한다. 직접 설치할 때는 Ubuntu보다 Debian을 권한다.
- Docker Desktop을 쓰고 있다면 그 WSL 배포판과의 연동은 끈다.
- 원문: https://containerlab.dev/windows/

## Ansible (WSL Debian 12)

Containerlab과 같은 WSL 안에 설치한다. 시스템 파이썬을 건드리지 않도록 가상환경을 쓴다.
저장소 맨 위 폴더에서 실행한다.

```bash
sudo apt update
sudo apt install -y python3-venv git make
python3 -m venv ~/.venvs/netauto
source ~/.venvs/netauto/bin/activate
pip install -r ansible/requirements.txt
ansible-galaxy collection install -r ansible/requirements.yml
```

- 터미널을 새로 열면 `source ~/.venvs/netauto/bin/activate`를 다시 한다.
- 버전은 `ansible/requirements.txt`와 `ansible/requirements.yml`에 고정해 둔다.
- 컬렉션은 GitHub에서 받으므로 `git`이 필요하다.
- 설치를 확인하려면 `make lint`를 실행한다.
- 장비를 다루는 방법은 [ansible/README.md](../ansible/README.md)에 있다.

## 단계별 랩 시험에 필요한 것

`make test LAB=02-vlan`은 802.1Q 태그를 확인하려고 리눅스 호스트의 `tcpdump`를 비밀번호 없는
`sudo`로 실행한다. 없으면 설치한다.

```bash
sudo apt install -y tcpdump
```

## 맥북에어 M1 (보조)

- OrbStack 같은 도구로 arm64 리눅스 VM을 만들고 그 안에 Containerlab을 설치한다.
- ARM64 이미지가 있는 FRR, Nokia SR Linux 위주로 가볍게만 쓴다. 메모리가 8GB라 노드 수를 적게 잡는다.
- 원문: https://containerlab.dev/macos/

## 이미지

모든 랩은 공개 이미지 하나를 쓴다. 라우터, 스위치, PC가 모두 이 이미지다.
처음 랩을 띄울 때 자동으로 받지만, 미리 받아 둘 수도 있다.

```bash
docker pull quay.io/frrouting/frr:containerlab-10.7.1
```

- 원문: https://containerlab.dev/manual/kinds/frr/

## Arista cEOS는 쓰지 않는다

처음에는 스위치에 cEOS를 쓰려고 했다. cEOS는 arista.com에 가입해서 받아야 하고 저장소나 CI에
넣을 수 없다. 누구나 같은 망을 똑같이 띄울 수 있도록, 스위치는 FRR 이미지 안의 리눅스 브리지
(VLAN 필터링, 커널 STP)로 대신한다. cEOS 이미지는 받지 않아도 된다.

## Cisco IOL을 쓰지 않는 이유

Containerlab이 Cisco IOL을 지원하지만, 이미지는 Cisco Modeling Labs(CML) 설치 파일에서 꺼내야 한다.
Cisco 문서에는 그 이미지를 CML 밖에서 제대로 된 라이선스 없이 쓰는 것은 금지라고 나와 있다.
진짜 Cisco IOS 명령 연습은 CML Free나 Packet Tracer에서 따로 한다.

- https://containerlab.dev/manual/kinds/cisco_iol/
- https://developer.cisco.com/docs/modeling-labs/cml-free/
