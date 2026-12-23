LAB := labs/00-two-node/lab.clab.yml

.PHONY: lab destroy ping

lab:
	sudo containerlab deploy -t $(LAB)

destroy:
	sudo containerlab destroy -t $(LAB) --cleanup

ping:
	docker exec clab-two-node-r1 ping -c 3 10.0.12.2
