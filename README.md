# Votee Wordle Solver — hướng dẫn chạy bài test

Bot tự động đoán từ 5 chữ cái qua API `https://wordle.votee.dev:8000`.
Bài test dùng endpoint **`GET /random`**.

## 1. Cài đặt

Cần Python 3.10+ (khuyến nghị 3.13). `python3` trên máy nếu là 3.7 sẽ không chạy được.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install requests
```

## 2. Chạy bài test

```bash
python wordle_solver.py
```

Lệnh này gọi `GET /random?guess=...&size=5&seed=...`. Mỗi ván tự sinh một `seed` để mọi lượt đoán cùng ván trúng **cùng một từ**.

Ví dụ output:

```
=== Game 1/1 [random]  (seed=123456) ===
Attempt 1: guessing 'CRANE'  (9979 candidates left)
  Feedback: ('absent', 'present', ...)
...
Solved in 4 guesses: TRACE
```

### Tùy chọn hữu ích khi demo

```bash
# Cố định seed — cùng một từ, dễ replay khi ghi hình
python wordle_solver.py --seed 42

# Chơi nhiều ván, in win rate
python wordle_solver.py --games 10 --quiet
```

## 3. Tự kiểm tra trước khi demo (không phải bài test)

```bash
# Đoán vào một từ biết trước — GET /word/{word}
python wordle_solver.py --mode word --word crane

# Daily puzzle — GET /daily
python wordle_solver.py --mode daily
```
