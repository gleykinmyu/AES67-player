from pathlib import Path
import sys

data = Path(sys.argv[1]).read_bytes()
assert len(data) == 24000 * 24
frames = [
    [
        int.from_bytes(data[i + j : i + j + 3], "little", signed=True) / 8388607
        for j in range(0, 24, 3)
    ]
    for i in range(0, len(data), 24)
]
assert all(not any(row) for row in frames[:720])
assert all(len(set(row[1:])) == 1 for row in frames)
print(min(map(min, frames[720:])), max(map(max, frames)), frames[720])
assert all(0.7 < min(row) <= max(row) <= 0.8912511 for row in frames[720:])
assert all(abs(row[1] - 0.89125094) < 0.0001 for row in frames[1000:])
assert any(row[0] != row[1] for row in frames)
print("PASS 8xS24, delay 240, silence, ceiling, isolation")
