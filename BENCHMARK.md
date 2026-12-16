# Performance measurements

One Windows 11 workstation, Python 3.14.4, psutil 7.2.2, NumPy 2.4.4 with OpenBLAS. These are wall-clock observations for the specified work. They do not establish an overall Windows speedup. No RAM upgrade, driver change or Windows setting change was part of the comparisons.

Each experiment warmed both variants once, excluded warm-ups and alternated the order of timed runs. Odd pairs ran default first. Even pairs ran managed first. All tables show **default → managed**, independent of run order. Changes compare medians of each condition, calculated before rounding. Lower values are better. Other desktop activity and thermal drift were uncontrolled.

## CPU vector search

Two independent eight-pair runs. PCGuvnah finished the entire batch sooner in **16 of 16 pairs**. All six jobs returned the same ordered result digests under both policies, including warm-ups.

| Median | First run | Repeat run | Repeat change |
|---|---:|---:|---:|
| Full batch | 3.169 → 1.107 s | 3.163 → 1.166 s | −63.1% |
| First job | 3.129 → 0.543 s | 3.140 → 0.583 s | −81.4% |
| Peak summed working set | 600.0 → 290.5 MiB | 599.9 → 290.5 MiB | −51.6% |
| Peak summed private commit | 2818.1 → 444.7 MiB | 2818.1 → 444.7 MiB | −84.2% |

Run `python -m pcguvnah compare --pairs 8` twice in the same environment. Use a quiet machine with at least 3.5 GiB available RAM. Each batch starts six independent workers with seeds 0 through 5. Each builds 32,768 generated vectors of dimension 384, then evaluates four groups of 128 maximum-inner-product queries. The harness checks the ordered winning indices using SHA-256. It includes process startup and index generation in wall time. The first worker is the foreground job.

Default launches all six immediately with inherited BLAS settings. Managed uses six CPU slots and two threads per job, allowing three at a time. Five background workers also receive below-normal priority. The comparison measures the combined effect. A system with existing thread limits may see less benefit or a regression.

Times are detected by polling at roughly 40 ms intervals. The memory figures are the largest simultaneous sums of sampled worker values. The working set can count shared pages multiple times. Private commit includes memory that may not be resident. Neither represents free system memory. Short peaks can be missed. Small decimal places are included for recomputation, not precision claims.

### First run

| Pair | Batch (s) | First (s) | Peak working set (MiB) | Private commit (MiB) |
|---|---:|---:|---:|---:|
| 1 | 3.2145 → 1.0882 | 3.132 → 0.5427 | 599.8867 → 290.5117 | 2818.1094 → 444.7773 |
| 2 | 3.2365 → 1.1265 | 3.2357 → 0.5451 | 600.0586 → 290.4219 | 2818.0742 → 444.5508 |
| 3 | 3.2508 → 1.0844 | 3.2501 → 0.5422 | 600.3867 → 290.582 | 2818.4102 → 444.6602 |
| 4 | 3.0859 → 1.0853 | 3.0852 → 0.5426 | 600.3008 → 290.4609 | 2818.375 → 444.7148 |
| 5 | 3.0606 → 1.1716 | 3.0598 → 0.5848 | 599.9727 → 290.4609 | 2818.0195 → 444.707 |
| 6 | 2.9809 → 1.0866 | 2.3699 → 0.5421 | 599.6406 → 290.3672 | 2818.0117 → 444.5156 |
| 7 | 3.1256 → 1.1671 | 3.1252 → 0.5848 | 599.6445 → 290.6016 | 2817.7617 → 444.832 |
| 8 | 3.2125 → 1.1271 | 3.2116 → 0.5433 | 600.5 → 289.8164 | 2818.4102 → 444.6211 |

### Repeat run

| Pair | Batch (s) | First (s) | Peak working set (MiB) | Private commit (MiB) |
|---|---:|---:|---:|---:|
| 1 | 3.1495 → 1.1292 | 3.1075 → 0.5923 | 599.7578 → 290.2734 | 2818.082 → 444.6797 |
| 2 | 3.0812 → 1.169 | 3.0383 → 0.5829 | 600.2148 → 290.6016 | 2818.2891 → 444.7578 |
| 3 | 3.2017 → 1.1672 | 3.1604 → 0.5832 | 599.8867 → 290.3984 | 2817.9727 → 444.5781 |
| 4 | 3.1609 → 1.1261 | 3.1195 → 0.5432 | 600.1523 → 290.6328 | 2818.3711 → 444.8516 |
| 5 | 3.3528 → 1.1698 | 3.3525 → 0.5857 | 599.8633 → 290.3984 | 2818.0859 → 444.6328 |
| 6 | 3.2941 → 1.1246 | 3.2525 → 0.542 | 599.9805 → 290.5078 | 2818.0117 → 444.7422 |
| 7 | 2.9569 → 1.2134 | 2.6303 → 0.6411 | 599.5117 → 290.4609 | 2817.5586 → 444.6641 |
| 8 | 3.1651 → 1.1651 | 3.1645 → 0.583 | 599.8945 → 290.6055 | 2818.1562 → 444.7695 |

## GPU scheduling for Blender

**Use exclusive GPU access for lower peak memory or an earlier priority result. Leave it off for fastest completion of this pair.** The first render finished sooner in four of four pairs. The full batch was slower in four of four.

| Median | Concurrent → exclusive | Change |
|---|---:|---:|
| First render | 4.531 → 3.739 s | −17.5% |
| Full batch | 4.551 → 7.457 s | +63.9% |
| Peak summed working set | 754.0 → 382.2 MiB | −49.3% |
| Peak additional VRAM | 1249 → 624 MiB | −50.0% |

Install Pillow and provide a trusted Blender executable. The test requires a single CUDA device, NVIDIA telemetry, 3 GiB free VRAM and 4 GiB available RAM.

```powershell
python -m pip install Pillow
python -m pcguvnah.renderbench "FULL_PATH_TO_BLENDER_EXE" --pairs 4
```

Blender 5.3.0 ran the default factory scene in background mode using Cycles CUDA, 768 × 512, 256 samples, two distinct seeds, denoising and adaptive sampling disabled. Default started both instances at once. Managed used the exclusive GPU flag, one CPU thread request and a 1,280 MiB VRAM estimate per job. It launched the priority render first and waited for it to exit before starting the other. Timings include startup, rendering and saving temporary PNG files. No project files were used.

An initial 96-sample pilot failed a strict pixel hash check. A second warm-up could not verify GPU activity. Neither contributed timings. The full experiment used a longer render and compared decoded 8-bit RGBA values with the first warm-up for each seed. Rejection limits were a difference above one level in any channel or changes in more than 0.01% of all channel values per pair of images. Across the accepted batches at most 7 of 3,145,728 channel values differed, each by one level. Images were visually equivalent by this numeric criterion, not byte-identical.

The VRAM figure is the largest observed drop in device-wide free VRAM from each batch's starting point. Polls were spaced by 200 ms plus sensor time. Other GPU activity can affect the value. It is not per-process allocation data.

| Pair | Batch (s) | First (s) | Peak working set (MiB) | Additional VRAM (MiB) |
|---|---:|---:|---:|---:|
| 1 | 4.59 → 7.4689 | 4.5495 → 3.7505 | 763.0156 → 381.1719 | 1249 → 625 |
| 2 | 4.7134 → 7.4458 | 4.6726 → 3.7283 | 763.7852 → 382.918 | 1249 → 624 |
| 3 | 4.5036 → 7.613 | 4.5036 → 3.8559 | 744.7656 → 381.5742 | 1254 → 624 |
| 4 | 4.5115 → 7.3826 | 4.5115 → 3.6261 | 745.0547 → 382.9648 | 1249 → 624 |

## Automatic foreground protection under CPU contention

The protected CPU task took **582.6 ms with regulation off and 445.7 ms with local regulation on**, a 23.5% lower median across 12 observations per condition. This measures completion time for a protected compute task under sustained pressure. It does not measure GUI input latency, application launch speed, total throughput or an incremental benefit from AI. Background work can take longer.

Two independently launched, normal-priority Python workers each ran seven threads continuously hashing generated 1 MiB buffers. A separate protected normal-priority Python process computed 100 SHA-256 hashes of a fixed 1 MiB buffer per observation. The hash result was checked for consistency. Each block recorded three observations after both workers reached the expected Windows priority, with a further 400 ms settling period. Each observation was checked against both worker priorities and the protected process priority. The two workers stayed alive between blocks. This test excludes time to detect contention. Normal priority was restored between modes. The local controller chose below-normal priority automatically under load.

| Pair | First condition | Off (ms) | Local auto (ms) |
|---|---|---|---|
| 1 | Off | 662.1, 558.2, 471.1 | 448.4, 423.6, 444.1 |
| 2 | Local auto | 568.6, 562.9, 575.5 | 450.0, 437.8, 441.8 |
| 3 | Off | 595.9, 573.3, 589.7 | 450.6, 424.6, 453.0 |
| 4 | Local auto | 599.0, 607.7, 604.2 | 451.0, 447.2, 428.3 |

The median was lower in all four paired blocks. A longer pilot with ten threads per worker and 400 hashes per observation reached the workload time limit before the last block completed. Its timings are excluded. Separately, an automatic Codex request successfully selected the balanced profile. The foreground experiment above did not use model calls.
