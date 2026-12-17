# Контракт API (бэкенд <-> фронтенд)

Базовые параметры: порог освоения = 60 баллов итоговой диагностики; малая выборка = n < 15.

## GET /api/goals
```json
[{"goal_code":"5.1.2.16","title":"Сравнение обыкновенных дробей","n":77,"mastery_share":0.58,"small_sample":false}]
```

## GET /api/compare?goal=5.1.2.16
Сравнение только сопоставимых классов (один язык, близкий входной балл).
```json
{"goal_code":"5.1.2.16","pairs":[
 {"language":"ru","A":{"classes":["5A"],"n":24,"hours":6,"mean_gain":20.2,"small_sample":false},
  "B":{"classes":["5B"],"n":23,"hours":5,"mean_gain":8.4,"small_sample":false}},
 {"language":"kz","A":{"classes":["5V"],"n":22,"hours":6,"mean_gain":20.3,"small_sample":false},
  "B":{"classes":["5G"],"n":8,"hours":5,"mean_gain":7.4,"small_sample":true}}]}
```

## GET /api/plan
```json
{"before":{"5.1.1.1":5,"5.1.2.16":4,"5.1.2.20":5,"5.2.1.3":5},
 "after":{"5.1.1.1":4,"5.1.2.16":5,"5.1.2.20":5,"5.2.1.3":5},
 "moved":{"from":"5.1.1.1","to":"5.1.2.16","hours":1},
 "reason":"..."}
```
Правило: час забирается у цели с наибольшей долей освоивших, отдаётся цели с наименьшей. Общее число часов не меняется.
