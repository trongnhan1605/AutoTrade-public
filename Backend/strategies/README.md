# Strategies

## Bat Buoc Cho Moi Dev

Truoc khi tao, sua, backtest, sweep tham so, hoac publish bat ky strategy nao trong thu muc nay, phai doc va tuan thu muc **Quy uoc backtest** ben duoi. Neu strategy/backtest khong chung minh duoc khong lookahead theo cac rule nay thi report khong duoc xem la hop le va khong duoc dung de dua len live.

Moi backtest moi cung phai tuan thu [BACKTEST_WORKFLOW_STANDARD.md](../../docs/BACKTEST_WORKFLOW_STANDARD.md), bao gom JSON report de hien thi tren chart va Excel summary de review/so sanh strategy. Khi audit tung lan backtest, copy/dien [BACKTEST_VALIDATION_CHECKLIST.md](../../docs/BACKTEST_VALIDATION_CHECKLIST.md).

Thu muc nay chi nen giu code strategy/backtest runner va tai lieu. Report JSON de show chart nam trong `reports/`; cac JSON tong hop noi bo nam trong `../backtesting/reports/internal/`. Bang tong hop cho nguoi doc nen xem bang Excel trong `reports/`.

Inventory chi tiet hien tai nam trong [STRATEGY_SOURCE_INVENTORY.md](../../docs/STRATEGY_SOURCE_INVENTORY.md). Truoc khi move/xoa file strategy hoac report, doi chieu inventory nay va kiem tra import/reference.

## Cach phan loai thu muc

- Root `strategies/`: strategy dang research/active backtest va helper ma live/backtest con import truc tiep.
- `reports/`: report cua strategy dang active research hoac dang can dashboard/chart load.
- `../backtesting/reports/internal/`: JSON tong hop noi bo cua cac lan batch/orchestration backtest, khong dung de doc thu cong.
- `archive/`: strategy cu, strategy bi loai, experiment, sweep/report cu. Code trong day co the chay lai de doi chieu nhung khong nen import cho live moi.
- `archive/docs/`: ghi chu nghien cuu, ket qua sweep dang markdown.
- `archive/reports/`: report cu, report batch/sweep, report cua strategy da loai hoac chua uu tien.
- `live/`: filesystem registry cho bot live/dashboard. Khong sua/move file trong day neu khong co yeu cau ro.

## Dang giu lai o root

1. `SHSL_4H_Barrier_Requote_Trailing_V1`
   - file: [shsl_4h_barrier_requote_trailing_v1.py](./shsl_4h_barrier_requote_trailing_v1.py)
   - muc dich: research/backtest SH/SL 4h tu OHLCV local streaming, tao can SH-SH/SL-SL, requote limit moi 4h, SL 2%, TP/trailing theo R.

2. `SHSL_4H_Barrier_Breakout_Trailing_V1`
   - file: [shsl_4h_barrier_breakout_trailing_v1.py](./shsl_4h_barrier_breakout_trailing_v1.py)
   - muc dich: research/backtest cung bo can SH-SH/SL-SL cua strategy tren, nhung danh breakout: close 4h cat len can tren thi BUY market, close 4h cat xuong can duoi thi SELL market, SL/TP/trailing theo R.

3. `SHSL_4H_Barrier_Breakout_Trailing_V1_Base_4p8`
   - file: [shsl_4h_barrier_breakout_trailing_v1_base_4p8.py](./shsl_4h_barrier_breakout_trailing_v1_base_4p8.py)

4. `SHSL_4H_Barrier_Breakout_Trailing_V1_Base_4p8_SELL_ATR_Filter`
   - file: [shsl_4h_barrier_breakout_trailing_v1_base_4p8_sell_atr_filter.py](./shsl_4h_barrier_breakout_trailing_v1_base_4p8_sell_atr_filter.py)
   - ly do giu: PnL/PF dang tot hon ban base 4h, dang dang de tiep tuc research.

5. `SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p0`
   - file: [shsl_1h_barrier_breakout_trailing_v1_base_2p0.py](./shsl_1h_barrier_breakout_trailing_v1_base_2p0.py)
   - ly do giu: engine/dependency cho ban Entry Filter va live 1h, khong xem report base 2.0 la edge rieng.

6. `SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p4_Entry_Filter`
   - file: [shsl_1h_barrier_breakout_trailing_v1_base_2p4_entry_filter.py](./shsl_1h_barrier_breakout_trailing_v1_base_2p4_entry_filter.py)
   - ly do giu: PnL duong tren tap trade lon; la ung vien chinh cua nhom SHSL 1h.

7. `SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p6_BUY_Only_Gap_Filter`
   - file: [shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter.py](./shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter.py)
   - ly do giu: bien the research chi vao BUY khi close 1h breakout len upper SH/SH barrier, base 2.6%, loai setup break qua sat line voi `break_gap_ratio < 0.0005`.

8. `SHSL_1H_Barrier_Breakout_Trailing_V1_Base_2p4_SELL_Only_Gap_Filter`
   - file: [shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter.py](./shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter.py)
   - ly do giu: bien the research chi vao SELL khi close 1h breakout xuong lower SL/SL barrier, base 2.4%, loai setup break qua sat line voi `break_gap_ratio < 0.00186451`.

9. `Daily1D_H1_PeakBottom_Barrier_Requote_Trailing_V1_Base_5p8`
   - file: [daily1d_h1_peak_bottom_barrier_requote_trailing_v1_base_5p8.py](./daily1d_h1_peak_bottom_barrier_requote_trailing_v1_base_5p8.py)
   - ly do giu: PnL/PF duong, dang de tiep tuc kiem dinh them theo nam va out-of-sample.

10. `Daily1D_H1_PeakBottom_Barrier_Requote_Trailing_V1_Base_5p8_MomentumVolumeFilter`
   - file: [daily1d_h1_peak_bottom_barrier_requote_trailing_v1_base_5p8_momentum_volume_filter.py](./daily1d_h1_peak_bottom_barrier_requote_trailing_v1_base_5p8_momentum_volume_filter.py)
   - ly do giu: bien the co filter dang cho PF/PnL tot hon base trong report hien tai.

11. `Bias4H_SHSL_1HSignal_15MExecution_Trailing_3R_V1`
   - file: [bias4h_shsl_1h_signal_15m_execution_trailing_3r_v1.py](./bias4h_shsl_1h_signal_15m_execution_trailing_3r_v1.py)
   - ly do giu: da promote tu archive vi co PnL duong, trade count lon, PF > 1.1 va workflow co 4h bias -> 1h signal -> 15m execution.

12. Sweep/backtest utility
   - [sweep_shsl_1h_barrier_breakout_base_ratio_0p2_to_10p0.py](./sweep_shsl_1h_barrier_breakout_base_ratio_0p2_to_10p0.py)
   - [sweep_shsl_1h_barrier_breakout_base_ratio_0p2_to_15p0.py](./sweep_shsl_1h_barrier_breakout_base_ratio_0p2_to_15p0.py)
   - [run_strategy_provider_sweep_0p2_to_5p0.py](./run_strategy_provider_sweep_0p2_to_5p0.py)
   - [run_bingx_validation_from_binance_sweep.py](./run_bingx_validation_from_binance_sweep.py)

13. Wrapper/variant dang nam trong sweep hoac research active
   - [shsl_1h_gap_filter_combo_v1.py](./shsl_1h_gap_filter_combo_v1.py)
   - [shsl_4h_breakout_tight_barrier_v1.py](./shsl_4h_breakout_tight_barrier_v1.py)
   - [daily1d_h1_peak_bottom_fast_tp_v1.py](./daily1d_h1_peak_bottom_fast_tp_v1.py)

14. Triangle/Meta-LGBM research modules dang phu thuoc live/report review
   - [triangle_peak_bottom_1h_sell_breakout_trailing_v1.py](./triangle_peak_bottom_1h_sell_breakout_trailing_v1.py)
   - [triangle_peak_bottom_1h_sell_breakout_trailing_v1_base_2p4_meta_lgbm.py](./triangle_peak_bottom_1h_sell_breakout_trailing_v1_base_2p4_meta_lgbm.py)
   - [triangle_peak_bottom_1h_long_breakout_trailing_v1.py](./triangle_peak_bottom_1h_long_breakout_trailing_v1.py)
   - [triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_meta_lgbm.py](./triangle_peak_bottom_1h_long_breakout_trailing_v1_base_3p6_meta_lgbm.py)
   - [shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter_meta_lgbm.py](./shsl_1h_barrier_breakout_trailing_v1_base_2p4_sell_only_gap_filter_meta_lgbm.py)
   - [shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_meta_lgbm.py](./shsl_1h_barrier_breakout_trailing_v1_base_2p6_buy_only_gap_filter_meta_lgbm.py)

15. PredictModel research entrypoint
   - [predict_model_ae_liteformer_12h_v1.py](./predict_model_ae_liteformer_12h_v1.py)

16. MSNR research/backtest module
   - [msnr_1h_sweep_choch_retest_v1.py](./msnr_1h_sweep_choch_retest_v1.py)
   - muc dich: research MSNR co the backtest tren `bitget` BTCUSDT truoc khi xem xet live BingX. Rule hien tai: H4 bias tu SH/SL, H1 sweep SNR + CHoCH/BOS, entry market sau khi nen 1h dong, execution 5m, STL theo sweep extreme, TP theo SNR doi dien hoac R multiple.

## File helper giu lai

- [strategy_shared_utils.py](./strategy_shared_utils.py)
- [technical_indicators.py](./technical_indicators.py)

`technical_indicators.py` giu helper EMA/MACD/RSI dung chung. Batch10 suite va report batch10 da bi xoa khoi archive vi khong con dang uu tien nghien cuu.

## Da dua vao archive

Nhung strategy khong con uu tien da duoc move vao:

- [archive/inactive_20260423](./archive/inactive_20260423)
- [archive/inactive_20260506](./archive/inactive_20260506)

Trong do co ca:

- `triangle_pending_requote_4h.py`
- `shsl_1h_barrier_breakout_trailing_v1_base_2p4.py` vi report base khong filter am va khong con la dependency live/current research.
- `ema_pullback_4h_persistent_arm_trailing_v1.py` da move sang [archive/inactive_20260525](./archive/inactive_20260525) trong cleanup phase 2 vi khong con non-archive import/reference.

Archive cu van nam trong:

- [archive/legacy_active](./archive/legacy_active)
- [archive/reports](./archive/reports)
- [archive/docs](./archive/docs)

## Ghi chu

- Thu muc [live](./live) duoc giu rieng cho filesystem registry cua worker/dashboard.
- Dua them file vao [live](./live), hoac bat `IS_ACTIVE = True` / `IS_LIVE_READY = True`, la hanh dong publish live va bat buoc phai co xac nhan ro cua operator trong chat/task hien tai.
- Neu chua co approval ro, strategy trong [live](./live) phai de `IS_ACTIVE = False` va `IS_LIVE_READY = False`.
- Thu muc root nay khong con co muc tieu giu day du moi strategy nhu truoc; chi giu phan dang dung va helper phu thuoc truc tiep.

## Quy uoc backtest

- Du lieu tu `get_chart_data()` dang tra `timestamp = Open_time`, khong phai close time. Khi can thoi diem xac nhan nen dong, phai tinh `close_time = Open_time + interval` neu row khong co `Close_time` rieng.
- EMA va moi dieu kien signal chi duoc tinh bang `Close_price` cua cac nen da dong. Voi nen signal co `Open_time = T` va interval `1h`, signal chi duoc xem la xac nhan tai `T + 1h`.
- Setup chi duoc xac nhan sau khi cay nen signal dong hoan toan. Khong duoc dung gia tri EMA, structure, peak/bottom, SH/SL, hay bat ky signal nao cua cay chua dong.
- Lenh chi duoc dat cho window tiep theo sau thoi diem setup duoc xac nhan. Khong duoc de cay signal vua dong dong thoi la cay fill/exit cua lenh do.
- Neu signal timeframe la `1h` va intrabar la `15m`, voi signal candle `Open_time = T`, pending chi duoc mo phong trong window `[T + 1h, T + 2h)`. Vi du nen 1h `23:00 -> 00:00` chi duoc dung cac nen 15m `00:00, 00:15, 00:30, 00:45` de fill/SL/TP/trailing; khong duoc dung `23:00, 23:15, 23:30, 23:45`.
- Neu dung intrabar de mo phong execution sau setup timeframe lon hon, phai tach ro 2 tang:
  - Tang signal: nen lon dong roi moi tinh setup va dat lenh.
  - Tang execution: chi duoc dung du lieu intrabar co `Open_time >= close_time` cua nen signal va `Open_time < close_time + signal_interval` de mo phong fill, SL, TP, trailing.
- Backtest intrabar mac dinh phai dung rule trung gian de mo phong duong gia trong nen:
  - Nen xanh: `open -> low -> high -> close`
  - Nen do: `open -> high -> low -> close`
- Trong tung segment gia cua intrabar, phai xu ly theo thu tu thoi gian noi bo: fill entry neu gia di qua entry, sau do moi cap nhat trailing va kiem tra SL/TP theo segment hien tai.
- Khong duoc dung truc tiep toan bo `high/low` cua mot cay intrabar de vua fill lenh, vua trailing, vua exit ma khong co thu tu noi bo. Cach do gay `intrabar bias`, de dan toi lookahead/lookbias.
- Backtest nao dung intrabar phai co invariant kiem tra: `filled_at_time >= signal_close_time`. Voi pending song dung 1 signal window, `filled_at_time` cung phai nho hon close time cua signal window ke tiep.
- Neu mot strategy khong the mo phong theo tick/1m, thi phai ghi ro `fill_assumption` trong report hoac meta cua strategy.
- Moi backtest hop le phai ghi JSON report co the hien thi tren chart va Excel summary theo chuan trong [BACKTEST_WORKFLOW_STANDARD.md](../../docs/BACKTEST_WORKFLOW_STANDARD.md).
- Moi lan audit strategy/backtest phai dung [BACKTEST_VALIDATION_CHECKLIST.md](../../docs/BACKTEST_VALIDATION_CHECKLIST.md) hoac ghi ro ly do bo qua.
- Mac dinh cho cac backtest sau nay: dung du lieu `binance` va lay toan bo lich su hien co trong DB. Chi gioi han nam hoac doi provider khi co yeu cau ro rang.
