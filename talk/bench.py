"""Замер голоса: загрузка Tts и первое/следующие предложения. Запуск: python talk/bench.py"""
import time
import engines, text

t0 = time.perf_counter()
tts = engines.Tts()
t1 = time.perf_counter()
print(f"загрузка Tts: {t1 - t0:.2f} с")
for i, s in enumerate(text.sentences("Доброе утро. Спала ты сегодня неплохо, почти восемь часов. Пульс ниже обычного, это хорошо.")):
    a = time.perf_counter()
    pcm = tts.synth(s)
    b = time.perf_counter()
    dur = len(pcm) / 2 / tts.rate
    print(f"предложение {i + 1}: синтез {b - a:.2f} с, звук {dur:.2f} с — «{s}»")
