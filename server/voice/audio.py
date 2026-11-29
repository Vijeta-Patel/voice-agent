"""Audio conversion for phone calls: Twilio sends 8 kHz G.711 mu-law; Wispr wants 16 kHz PCM16 mono.
Pure Python (audioop is gone in Python 3.13), table-driven so a 20 ms frame costs microseconds."""
import array
import sys

_BIAS, _CLIP = 0x84, 32635


def _ulaw_decode(u: int) -> int:
    u = ~u & 0xFF
    sign, exponent, mantissa = u & 0x80, (u >> 4) & 0x07, u & 0x0F
    sample = (((mantissa << 3) + _BIAS) << exponent) - _BIAS
    return -sample if sign else sample


def _ulaw_encode(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    if sample < 0:
        sample = -sample
    sample = min(sample, _CLIP) + _BIAS
    exponent, mask = 7, 0x4000
    while exponent > 0 and not sample & mask:
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


_DECODE = array.array("h", [_ulaw_decode(i) for i in range(256)])
_ENCODE = bytes(_ulaw_encode(s) for s in range(-32768, 32768))


def _to_le(a: array.array) -> bytes:
    if sys.byteorder == "big":
        a.byteswap()
    return a.tobytes()


def _from_le(pcm: bytes) -> array.array:
    a = array.array("h", pcm[: len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        a.byteswap()
    return a


def mulaw_to_pcm16(data: bytes) -> bytes:
    return _to_le(array.array("h", (_DECODE[b] for b in data)))


def pcm16_to_mulaw(pcm: bytes) -> bytes:
    return bytes(_ENCODE[s + 32768] for s in _from_le(pcm))


def resample(pcm: bytes, from_rate: int, to_rate: int) -> bytes:
    """Linear-interpolation resampler for mono PCM16. Good enough for speech (8k <-> 16k)."""
    if from_rate == to_rate or not pcm:
        return pcm
    src = _from_le(pcm)
    n_out = max(1, int(len(src) * to_rate / from_rate))
    step = (len(src) - 1) / max(1, n_out - 1) if len(src) > 1 else 0
    out = array.array("h", bytes(2 * n_out))
    for i in range(n_out):
        pos = i * step
        j = int(pos)
        frac = pos - j
        a = src[j]
        b = src[j + 1] if j + 1 < len(src) else a
        out[i] = int(a + (b - a) * frac)
    return _to_le(out)
