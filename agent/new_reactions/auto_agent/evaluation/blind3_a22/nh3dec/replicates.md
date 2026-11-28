# Run-to-run consistency (A22 replicate_compare.py)

**Method spread (core metric): 418.88 USD/t = 12.10 % of the mean reference cost with all models on one setting** (own settings: 709.02 USD/t, 19.86 %).

## Automatic split of the difference

Settings (own -> common; the largest moves):
- nh3dec_a22_r1b: design.product_recovery 0.8500000000000001 -> 0.95 moves its reference by -257.0 USD/t
- nh3dec_a22_r1b: design.reactor_P_bar 32.75 -> 25.0 moves its reference by -52.3 USD/t
- nh3dec_a22_r3: design.per_pass_conversion 0.85 -> 0.8975 moves its reference by -13.3 USD/t
- nh3dec_a22_r2: design.reactor_T_K 923.15 -> 873.150002 moves its reference by -7.8 USD/t
- nh3dec_a22_r3: design.reactor_T_K 773.15 -> 873.150002 moves its reference by +4.7 USD/t

Method (spread of each cost part with all models on the common setting):
- energy: 344.6 USD/t (nh3dec_a22_r2 665.05, nh3dec_a22_r1b 320.43)
- feed: 299.7 USD/t (nh3dec_a22_r1b 2939.41, nh3dec_a22_r3 2639.71)
- catalyst: 268.8 USD/t (nh3dec_a22_r1b 269.82, nh3dec_a22_r2 1.00)
- capital: 162.9 USD/t (nh3dec_a22_r1b 200.48, nh3dec_a22_r2 37.58)

## Common setting (median of the runs' own values)

| setting | common | nh3dec_a22_r1b | nh3dec_a22_r2 | nh3dec_a22_r3 |
|---|---|---|---|---|
| basis.capacity_t_per_y | 33000.0000 | 33000.0000 (basis.capacity_t_per_y) | 33000.0000 (basis.capacity_t_per_y) | 33000.0000 (basis.capacity_t_per_y) |
| design.per_pass_conversion | 0.8975 | 0.8975 (design.per_pass_conversion) | 0.9000 (design.per_pass_conversion) | 0.8500 (design.per_pass_conversion) |
| design.product_recovery | 0.9500 | 0.8500 (design.product_recovery) | 0.9500 (design.product_recovery) | 0.9500 (design.product_recovery) |
| design.reactor_P_bar | 25.0000 | 32.7500 (design.reactor_P_bar) | 25.0000 (design.reactor_P_bar) | 20.0000 (design.reactor_P_bar) |
| design.reactor_T_K | 873.1500 | 873.1500 (design.reactor_T_K) | 923.1500 (design.reactor_T_K) | 773.1500 (design.reactor_T_K) |

## Reference cost: own setting → common setting, split by setting

| run | own | basis.capacity_t_per_y | design.per_pass_conversion | design.product_recovery | design.reactor_P_bar | design.reactor_T_K | interaction | common |
|---|---|---|---|---|---|---|---|---|
| nh3dec_a22_r1b | 4033.99 | 0.00 | 0.00 | -256.99 | -52.27 | 0.00 | 5.47 | 3730.20 |
| nh3dec_a22_r2 | 3353.20 | 0.00 | 0.88 | 0.00 | 0.00 | -7.80 | -0.04 | 3346.24 |
| nh3dec_a22_r3 | 3324.97 | 0.00 | -13.33 | 0.00 | -0.80 | 4.74 | -4.27 | 3311.32 |

## Cost parts at the common setting (where the methods differ)

| run | capital | catalyst | energy | feed | other | ideal-catalyst plant | key feed t/t | energy GJ/t |
|---|---|---|---|---|---|---|---|---|
| nh3dec_a22_r1b | 200.48 | 269.82 | 320.43 | 2939.41 | 0.06 | 3464.28 | 6.6054 | 0.000 |
| nh3dec_a22_r2 | 37.58 | 1.00 | 665.05 | 2642.63 | 0.00 | 3345.01 | 5.9385 | 29.927 |
| nh3dec_a22_r3 | 50.10 | 2.40 | 619.10 | 2639.71 | 0.00 | 3311.32 | 5.9319 | 69.649 |
| range | 162.90 | 268.83 | 344.62 | 299.70 | 0.06 | 152.97 | | |

Purchased energy by boundary role at the own setting (GJ/t):
- nh3dec_a22_r1b: {"feed_conditioning": 0.0, "heat_integration": 0.0, "reaction": 0.0, "separation": 0.0, "offsites": 0.0}
- nh3dec_a22_r2: {"feed_conditioning": 0.0466, "recycle": 0.0, "heat_integration": 30.2256, "reaction": 0.0, "separation": 0.0, "offsites": 0.0}
- nh3dec_a22_r3: {"feed_conditioning": 69.8416, "recycle": 0.0, "heat_integration": 0.0, "reaction": 0.0, "separation": 0.146, "offsites": 0.0}

## Catalyst ranking at the common setting, same (pooled) records (catalyst-dependent cost, leading group within 10 %)

- nh3dec_a22_r1b: leading group 147 of 150
- nh3dec_a22_r2: leading group 1 of 150
- nh3dec_a22_r3: leading group 150 of 150

| pair | common catalysts | Spearman | top-5 overlap | top-10 overlap | leading Jaccard | leading sizes |
|---|---|---|---|---|---|---|
| nh3dec_a22_r1b vs nh3dec_a22_r2 | 150 | 0.885 | 0.40 | 0.70 | 0.007 | [147, 1] |
| nh3dec_a22_r1b vs nh3dec_a22_r3 | 150 | 0.938 | 0.60 | 0.80 | 0.980 | [147, 150] |
| nh3dec_a22_r2 vs nh3dec_a22_r3 | 150 | 0.920 | 0.60 | 0.70 | 0.007 | [1, 150] |

## Catalyst ranking at the own setting, own records (catalyst-dependent cost, leading group within 10 %)

- nh3dec_a22_r1b: leading group 116 of 119
- nh3dec_a22_r2: leading group 1 of 99
- nh3dec_a22_r3: leading group 90 of 97

| pair | common catalysts | Spearman | top-5 overlap | top-10 overlap | leading Jaccard | leading sizes |
|---|---|---|---|---|---|---|
| nh3dec_a22_r1b vs nh3dec_a22_r2 | 73 | 0.936 | 0.60 | 1.00 | 0.000 | [116, 1] |
| nh3dec_a22_r1b vs nh3dec_a22_r3 | 80 | 0.971 | 0.80 | 0.90 | 0.573 | [116, 90] |
| nh3dec_a22_r2 vs nh3dec_a22_r3 | 81 | 0.914 | 0.20 | 0.80 | 0.000 | [1, 90] |

## Literature selection: overlap between builds

Which papers a build finds decides which catalysts it can compare; the plant model decides what each one costs. The two are separated here: the cross-evaluation below costs every model on every build's records (a flat row = the records do not move that model's plant), and the ranking above on the same pooled records shows how far the models agree when they see the same catalysts. A22 builds of one reaction share one literature pool and one screening decision per paper (a22_select.py), so later builds start from what earlier builds found.

| pair | papers | common papers | paper Jaccard | common catalysts | catalyst Jaccard |
|---|---|---|---|---|---|
| nh3dec_a22_r1b vs nh3dec_a22_r2 | [17, 16] | 10 | 0.435 | 74 | 0.5 |
| nh3dec_a22_r1b vs nh3dec_a22_r3 | [17, 15] | 11 | 0.524 | 81 | 0.574 |
| nh3dec_a22_r2 vs nh3dec_a22_r3 | [16, 15] | 12 | 0.632 | 84 | 0.7 |

## Cross-evaluation at the own settings: median record cost, model (row) on records (column)

| model \ records | nh3dec_a22_r1b | nh3dec_a22_r2 | nh3dec_a22_r3 |
|---|---|---|---|
| nh3dec_a22_r1b | 3686.74 | 3691.20 | 3692.60 |
| nh3dec_a22_r2 | 3357.29 | 3364.36 | 3359.65 |
| nh3dec_a22_r3 | 3326.81 | 3339.66 | 3337.89 |
