# 사용법: make help
# 다른 랩을 쓸 때는 LAB에 폴더 이름을 넣어요. 예: make lab LAB=01-basic

LAB  ?= 00-two-node
N    ?= r1
FROM ?= r1
TO   ?= 10.0.12.2

DIR   := labs/$(LAB)
TOPO  := $(DIR)/lab.clab.yml
CLAB  := sudo containerlab
# 이 랩에 속한 컨테이너만 고르는 필터
MINE   = --filter label=clab-topo-file=$(abspath $(TOPO))
# 노드 이름(r1 등)으로 실행 중인 컨테이너 찾기
node   = $$(docker ps -q $(MINE) --filter label=clab-node-name=$(1))

.DEFAULT_GOAL := help
.PHONY: help lab status cli ping save destroy clean check-topo

help: ## 명령 목록
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed -E 's/^([a-z-]+):.*## /  make \1\t/' | expand -t 18

check-topo:
	@test -f $(TOPO) || { echo "$(TOPO) 파일이 없어요. LAB 이름을 확인하세요."; exit 1; }

# WSL이나 PC를 껐다 켜면 컨테이너가 멈춘 채 남아 배포가 실패해요.
# 멈춘 컨테이너가 있으면 먼저 치워요. 장비에 저장한 설정은 그대로 남아요.
lab: check-topo ## 랩 띄우기 (PC를 껐다 켠 뒤에도 이걸로)
	@if [ -n "$$(docker ps -aq $(MINE) --filter status=exited)" ]; then \
		echo "멈춘 랩을 정리하고 다시 띄워요."; \
		$(CLAB) destroy -t $(TOPO); \
	fi
	$(CLAB) deploy -t $(TOPO)

status: check-topo ## 랩 상태 보기
	$(CLAB) inspect -t $(TOPO)

cli: ## FRR 라우터 접속 (예: make cli N=r2)
	@id=$(call node,$(N)); test -n "$$id" || { echo "$(N)이 떠 있지 않아요. make lab부터 하세요."; exit 1; }; \
	docker exec -it $$id vtysh

ping: ## ping 확인 (예: make ping FROM=r1 TO=10.0.12.2)
	@id=$(call node,$(FROM)); test -n "$$id" || { echo "$(FROM)이 떠 있지 않아요. make lab부터 하세요."; exit 1; }; \
	docker exec $$id ping -c 3 $(TO)

save: check-topo ## FRR 설정을 labs/<랩>/<노드>/frr.conf로 저장 (커밋용)
	@ids=$$(docker ps -q $(MINE) --filter label=clab-node-kind=frr); \
	test -n "$$ids" || { echo "떠 있는 FRR 라우터가 없어요."; exit 1; }; \
	for id in $$ids; do \
		n=$$(docker inspect -f '{{index .Config.Labels "clab-node-name"}}' $$id); \
		docker exec $$id vtysh -c 'write memory' >/dev/null && \
		mkdir -p $(DIR)/$$n && \
		docker exec $$id cat /etc/frr/frr.conf > $(DIR)/$$n/.frr.conf.tmp && \
		mv $(DIR)/$$n/.frr.conf.tmp $(DIR)/$$n/frr.conf && \
		echo "저장: $(DIR)/$$n/frr.conf" || exit 1; \
	done

destroy: check-topo ## 랩 내리기 (장비에 저장한 설정은 남음)
	$(CLAB) destroy -t $(TOPO)

clean: check-topo ## 랩을 내리고 장비 설정까지 삭제 (저장소의 frr.conf로 처음부터)
	$(CLAB) destroy -t $(TOPO) --cleanup
