# 🎯 Rencana Perbaikan Prompt — Clip Selection untuk Comedy

**Berdasarkan diskusi** — dokumen ini adalah rencana, bukan implementasi.

---

## 📋 Current State (Masalah)

### Prompt Sekarang (CLIP_SELECTION_PROMPT)
```
Too generic → LLM gak ngerti kriteria komedi Indonesia
No examples → LLM nebak sendiri mana punchline
Full transcript (8K chars) → freeze-tier overwhelm
Scoring 1-10 → terlalu banyak opsi, LLM bingung
```

### Akibat
- Pilih clip obrolan biasa (gak lucu)
- Punchline gak terdetect
- LLM truncate sebelum selesai analisa

---

## 🏗️ Phase 1: Prompt Restructure (Estimasi: 1 jam)

### 1.1 Ganti Kriteria — Komedi-Specific

| Saat Ini | Usulan |
|----------|--------|
| hook_strength | ✅ **punchline_detected** — apakah segmen ini punya twist/kejutan? |
| emotional_impact | ✅ **setup_quality** — seberapa bagus build-up sebelum punchline? |
| standalone_clarity | ✅ **reaction_present** — ada tawa/reaksi setelah punchline? |
| monetization_score | ✅ **standalone_ok** — bisa dipotong tanpa konteks? |
| — | ✅ **hook_quality** — apakah 3 detik pertama bikin penasaran? |

### 1.2 Scoring 1-3, Bukan 1-10

Free-tier LLM gak bisa bedain 7 vs 8. Pake sederhana:

| Score | Arti | Contoh |
|-------|------|--------|
| **3** | ✅ Bagus | Ada punchline, lengkap, standalone |
| **2** | ⚪ Lumayan | Lucu tapi butuh konteks |
| **1** | ❌ Skip | Obrolan biasa, gak ada twist |

### 1.3 Tambah Examples (Few-Shot Learning)

Contoh di prompt biar LLM punya referensi:

```
CONTOH PUNCHLINE BAGUS (score 3):
  Setup:  "temen gue bilang wah ini cocok banget buat lo..."
  → Punch: "...ternyata itu kain pel!" 
  → Reaksi: wkwkwkwkwk
  → Kenapa bagus: ada kejutan + reaksi audiens

CONTOH OBROLAN BIASA (score 1):
  "kemarin gue ke pasar, panas banget, terus pulang deh"
  → Kenapa jelek: gak ada twist, cuma cerita sehari-hari
```

### 1.4 Prompt Baru (Struktur)

```
[ROLE] Kamu kurator konten komedi Indonesia
[RULES] 4 kriteria komedi (punchline, setup, reaction, hook)
[EXAMPLES] 2 bagus + 2 jelek sebagai referensi
[CHUNK] Analisa satu segmen 30-45 detik per call
[OUTPUT] Scoring 1-3 + alasan singkat
```

---

## ⚙️ Phase 2: Pre-processing Logic (Estimasi: 2-4 jam)

Sebelum LLM dipanggil, transcribe diproses dulu:

### 2.1 Split into Chunks

```python
# Pseudo-code — bukan implementasi final
segments = split_by_pauses(transcribe, min_duration=30, max_duration=45)
# Atau split by interval
segments = split_by_interval(transcribe, interval_seconds=45, overlap=5)
```

### 2.2 Detection Layer (Cari Potensi Punchline Otomatis)

Sebelum LLM lihat, filter otomatis:

| Indikator | Deteksi | Weight |
|-----------|---------|--------|
| Laughter words | `wkwk, wkwkwk, hahaha, tertawa, gelak, laughter` | ✅ Prioritas tinggi |
| Reaction words | `astaga, anjir, buset, gila, ih, ampun` | ✅ Prioritas |
| Question hooks | kata tanya (`tau gak?, pernah gak?, bayangin?`) | ✅ Prioritas sedang |
| Volume spike | (butuh audio analysis) | ❌ Skip dulu |
| Jeda panjang | >3 detik sebelum reaksi | ✅ Bisa detek dari timestamp |

**Logika filter:**
```
FOR setiap segmen 45 detik:
    IF segmen mengandung wkwk/laughter → score +2 (candidate punchline)
    IF segmen mengandung kata reaksi → score +1
    IF segmen diawali hook question → score +1
    IF segmen durasi <30 detik → mungkin cuma filler
```

Segmen dengan score tinggi dikirim ke LLM duluan.
Segmen dengan score rendah di-skip kalo sudah cukup candidate.

### 2.3 LLM Per Segmen (Independent Scoring)

Bukan kirim full transcript → kirim **1 segmen per LLM call**:

```
Call 1: [00:00 - 00:45] → LLM score: 2/3
Call 2: [00:45 - 01:30] → LLM score: 1/3  
Call 3: [01:30 - 02:15] → LLM score: 3/3 ✅
Call 4: [02:15 - 03:00] → LLM score: 2/3
...
```

**Keuntungan**:
- Setiap call kecil (200-400 kata) — free-tier aman dari truncate
- Bisa parallel (kirim 3-4 segmen sekaligus) → lebih cepat
- Segmen gak saling mempengaruhi (gak ada bias sequence)

---

## 🧪 Phase 3: Post-processing (Estimasi: 1 jam)

Setelah dapet semua scores:

```
1. Urutkan segmen by score DESC
2. Pilih top 5 dengan durasi 30-60 detik
3. Pastikan minimal overlap (<10 detik antar clip)
4. Kalo overlap >10 detik → pilih yang score lebih tinggi
5. Konversi timestamp ke format cut (start_seconds, end_seconds)
```

---

## 🔄 Flow Baru (Diagram)

```
Transcribe (full)
     │
     ▼
[1] Split 45s chunks
     │
     ▼
[2] Auto-detect punchline markers
    ├── wkwk/laughter → weight +2
    ├── kata reaksi   → weight +1
    ├── hook question → weight +1
    └── total score   → sort priority
     │
     ▼
[3] LLM scores EACH chunk (independen)
    ┌──────────────┐
    │ Chunk 4: 3/3 │  ← punchline detected
    │ Chunk 7: 3/3 │  ← reaksi audiens
    │ Chunk 2: 2/3 │  ← hook bagus
    │ Chunk 1: 1/3 │  ← obrolan biasa
    └──────────────┘
     │
     ▼
[4] Pick top 3 → cut → upload
```

---

## 📊 Perbandingan: Sekarang vs Target

| Aspek | Sekarang | Target |
|-------|----------|--------|
| Input ke LLM | 8K chars transcript | 200-400 chars per chunk |
| LLM calls | 1 besar | 5-8 kecil (bisa parallel) |
| Scoring | 1-10 (7 kriteria) | 1-3 (5 kriteria komedi) |
| Examples di prompt | ❌ Gak ada | ✅ 2 bagus + 2 jelek |
| Pre-filter | ❌ Gak ada | ✅ Auto detect punchline |
| Truncate risk | ❌ Tinggi | ✅ Rendah (chunk kecil) |
| Biasa obrolan terpilih | ❌ Sering | ✅ Jarang (filter layer) |

---

## 🗓️ Estimasi Total

| Phase | Waktu | Yang Dikerjain |
|-------|-------|----------------|
| **1. Prompt restructure** | ~1 jam | Ubah prompt + rubrik + examples |
| **2. Pre-processing** | ~2-4 jam | Chunk logic + auto-detect layer |
| **3. Post-processing** | ~1 jam | Overlap check + ranking |
| **Total** | **~4-6 jam** | |

---

## 💬 Catatan

1. **Ini rencana diskusi** — belum ada kode yang ditulis
2. **Phase 1 bisa dicoba dulu** tanpa nambah layer coding — cukup edit prompt string
3. **Parallel LLM calls** butuh async logic atau threading — optional, bisa skip dulu (proses sequential juga ok)
4. **Model free-tier** (MiniMax-M3, deepseek-v4-flash) bakal jauh lebih reliable dengan chunk kecil
5. **Kalau butuh contoh implementasi** — bilang aja, gw bisa bantu pseudo-code atau potongan logic spesifik

---

## 🔜 Next Step

Mau mulai dari mana?
- **A)** Coba Phase 1 dulu — ubah prompt + test manual
- **B)** Langsung Phase 2 — tambah chunk logic
- **C)** Tunggu sampai decision
