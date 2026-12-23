# 0주차 노트: 2노드 랩

## 토폴로지

r1 (eth1, 10.0.12.1/30) ─── (eth1, 10.0.12.2/30) r2

## 실행

```bash
sudo containerlab deploy -t lab.clab.yml
docker exec -it clab-two-node-r1 vtysh -c "show interface brief"
docker exec clab-two-node-r1 ping -c 3 10.0.12.2
sudo containerlab destroy -t lab.clab.yml
```

## 체크포인트

- [ ] `containerlab deploy`로 두 노드가 뜬다
- [ ] r1에서 10.0.12.2로 ping이 된다

## 배운 점

(여기에 기록)
