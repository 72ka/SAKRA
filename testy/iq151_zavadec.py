"""Zavaděč Komenia 7934h (kód z kazety HH09613) na minimálním 8080: ověří, že čistý signál nahraje
skutečný zavaděč, ne jen náš dekodér. IN 86h bit 7 = úroveň signálu (vzorek > 0), takt 2 MHz."""
from __future__ import annotations

import numpy as np

# záznamy Intel HEX zavaděče, jak jsou na pásce (7900h–7985h, vstup 7934h)
ZAVADEC = [
    ":50790000065405C20279DB8647DB86A8F2097978079FF606D38678C90E01CD0079AA0779174FD21A793220EC835FC9CD187961"
    "CD187969C92E4C3E06D386CD0979F34FCD0079A9F23F79CD0079A9FA5179CD007906",
    ":36795000A9A9571E00CD1879ADC23479CD2B79E5CD2B79C1C5CD187971C1230B78B1C26479E5CD2B79C179ADC292F778ACC292F7"
    "CD2B79C1FBE9E0",
    ":0079340152",
]
VSTUP = 0x7934
CHYBA = 0xF792          # skok při nesouhlasu koncové adresy


def nahraj_zavadec(mem: bytearray) -> None:
    for r in ZAVADEC:
        bb = bytes.fromhex(r[1:])
        if bb[3] == 0:
            a = bb[1] << 8 | bb[2]
            mem[a:a + bb[0]] = bb[4:-1]


def spust(mem: bytearray, vzorky: np.ndarray, rate: int, takt: float = 2e6, max_s: float = 600.0):
    """Běží od 7934h. Vrací (výsledek, [(čas s, cíl skoku)]): 'spuštění' (skok jinam než 7934h),
    'chyba', 'konec signálu' nebo 'timeout'."""
    uroven = vzorky > 0
    n = len(uroven)
    A = B = C = D = E = H = L = 0
    cy = sgn = z = False
    zas: list[int] = [0]               # návratová adresa (zavaděč ji před skokem zahodí)
    skoky = []
    pc, cyk = VSTUP, 0
    rd = mem.__getitem__
    while True:
        t = cyk / takt
        if t > max_s:
            return "timeout", skoky
        op = rd(pc)
        if op in (0x06, 0x0E, 0x1E, 0x2E, 0x3E):
            v = rd(pc + 1)
            if op == 0x06:
                B = v
            elif op == 0x0E:
                C = v
            elif op == 0x1E:
                E = v
            elif op == 0x2E:
                L = v
            else:
                A = v
            pc += 2; cyk += 7
        elif op == 0x05:
            B = (B - 1) & 0xFF; sgn, z = bool(B & 0x80), B == 0; pc += 1; cyk += 5
        elif op in (0xC2, 0xF2, 0xFA, 0xD2):
            a = rd(pc + 1) | rd(pc + 2) << 8
            if {0xC2: not z, 0xF2: not sgn, 0xFA: sgn, 0xD2: not cy}[op]:
                if a == CHYBA:
                    return "chyba", skoky
                pc = a
            else:
                pc += 3
            cyk += 10
        elif op == 0xDB:
            i = int(t * rate)
            if i >= n:
                return "konec signálu", skoky
            A = 0x80 if uroven[i] else 0; pc += 2; cyk += 10
        elif op == 0xD3:
            pc += 2; cyk += 10
        elif op in (0x47, 0x4F, 0x57, 0x5F, 0x61, 0x69, 0x78, 0x79):
            if op == 0x47:
                B = A
            elif op == 0x4F:
                C = A
            elif op == 0x57:
                D = A
            elif op == 0x5F:
                E = A
            elif op == 0x61:
                H = C
            elif op == 0x69:
                L = C
            elif op == 0x78:
                A = B
            else:
                A = C
            pc += 1; cyk += 5
        elif op == 0x71:
            mem[H << 8 | L] = C; pc += 1; cyk += 7
        elif op in (0xA8, 0xA9, 0xAA, 0xAC, 0xAD, 0xB1):
            r = {0xA8: B, 0xA9: C, 0xAA: D, 0xAC: H, 0xAD: L, 0xB1: C}[op]
            A = A | r if op == 0xB1 else A ^ r
            cy, sgn, z = False, bool(A & 0x80), A == 0; pc += 1; cyk += 4
        elif op == 0x07:
            cy = bool(A & 0x80); A = (A << 1 | cy) & 0xFF; pc += 1; cyk += 4
        elif op == 0x17:
            c = bool(A & 0x80); A = (A << 1 | cy) & 0xFF; cy = c; pc += 1; cyk += 4
        elif op == 0x9F:
            A = -cy & 0xFF; sgn, z = bool(A & 0x80), A == 0; pc += 1; cyk += 4
        elif op == 0xF6:
            A |= rd(pc + 1); cy, sgn, z = False, bool(A & 0x80), A == 0; pc += 2; cyk += 7
        elif op == 0x83:
            r = A + E; cy = r > 0xFF; A = r & 0xFF; sgn, z = bool(A & 0x80), A == 0; pc += 1; cyk += 4
        elif op == 0x32:
            mem[rd(pc + 1) | rd(pc + 2) << 8] = A; pc += 3; cyk += 13
        elif op == 0xCD:
            zas.append(pc + 3); pc = rd(pc + 1) | rd(pc + 2) << 8; cyk += 17
        elif op == 0xC9:
            pc = zas.pop(); cyk += 10
        elif op == 0xE5:
            zas.append(H << 8 | L); pc += 1; cyk += 11
        elif op == 0xC5:
            zas.append(B << 8 | C); pc += 1; cyk += 11
        elif op == 0xC1:
            v = zas.pop() if zas else 0; B, C = v >> 8, v & 0xFF; pc += 1; cyk += 10
        elif op == 0x23:
            v = ((H << 8 | L) + 1) & 0xFFFF; H, L = v >> 8, v & 0xFF; pc += 1; cyk += 5
        elif op == 0x0B:
            v = ((B << 8 | C) - 1) & 0xFFFF; B, C = v >> 8, v & 0xFF; pc += 1; cyk += 5
        elif op in (0xF3, 0xFB):
            pc += 1; cyk += 4
        elif op == 0xE9:
            cil = H << 8 | L
            skoky.append((round(t, 2), cil))
            if cil != VSTUP:
                return "spuštění", skoky
            zas.append(0); pc = cil; cyk += 5
        else:
            raise ValueError(f"instrukce {op:02X} na {pc:04X} není v emulaci")
