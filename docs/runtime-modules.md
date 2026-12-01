# 実行モジュールと責務

Workbenchは通常のPython importで組み立てる。旧マクロを文字列として実行したり、
関数を共有辞書へ登録して結線する経路は持たない。
この文書は現在の構成と各モジュールの責務を示す。

## 登録と操作対象

- `__init__.py`：Packageの導入・解除、メニュー・ツールボタン、UIの所有。
- `runtime.py`：PDKごとのLibrary・ルータ・Extractorを保持し、現在のTechnologyから操作対象を選ぶ。
- `pdk.py`：PDKファイルの読込みとPCellモジュールの場所ごとの分離。
- `process.py` / `process_loader.py` / `layer_conventions.py`：プロセス宣言と共通レイヤ規約。
- `technology.py`：Technologyの検証と表示レイヤ番号の解決。

Libraryは開いているレイアウトから参照されるため、UI解除時にも残す。
メニュー、イベント接続、タイマー、ハイライトはそれぞれの所有者が解除する。
再インストールで同じメニューや監視処理を重複登録しない。

## 設計データと読み取り

- `ports.py`：ポートメタ情報、表示補助、Library参照の解決と保存先への同期。
- `component_records.py`：部品情報・内部経路の記録と、配線／抽出で共用する部品境界の判断。
- `extractor.py`：階層から部品・ポートを読み取る。
- `netlist.py`：光ポートの接続判定とJSON/CSV出力。
- `path_length.py` / `path_traces.py`：部品内経路を含む物理長計測と中心線。
- `extraction_ui.py` / `measurement_ui.py` / `check_ui.py`：上記結果の操作・表示。
- `view_markers.py`：配線・計測・Checkの描画だけを共用する小さな関数群。

Checkと計測が独自の接続判定を持たない。
未接続端子、接続不整合、定義不足で検査できない状態を区別する。
読み取り・ハイライト操作はレイアウトやUndo履歴を変更しない。

## 配線と編集

- `route_planner.py`：端点間の候補経路を計算する。
- `route_geometry.py`：生成・検査で共用する丸め曲線の計算と、自己交差・障害物・クリアランス検査。
- `router.py`：配線PCellと手描きPathの変換を提供する。
- `route_links.py`：インスタンスに接続先の識別情報を保存する。
- `route_properties.py`：配線本体／ガイドの選択を解決し、一本の幅・半径・レイヤをUndo付きで編集する。
- `route_editing.py`：Move/Partial後のFollow/ShoveとUndoを扱う。
- `routing_ui.py`：端点選択・プレビュー・配線バーの操作を受け持つ。

候補の探索、形状生成、KLayout上の編集を分ける。
`layout_helpers.edit_transaction`を配線挿入・Path変換・Follow/Shoveの編集に共用する。
予測できる入力エラーは編集前に検査し、途中失敗はその編集だけを取り消す。
KLayoutの空トランザクションは履歴に残らないため、直前のユーザー操作を誤ってUndoしないよう区別する。

宣言された部品の内部は配線候補として再探索しない。宣言のない親セルのポートは子の別名として扱う。
手描きPathの局所的な半径縮小は既存仕様として許し、自動配線・修正では同じ計算で縮小を拒否する。
配線の保存上のPCellキーと画面に表示する名前は分離している。
`PolygonWG_v10`は保存済み参照のために残す識別子であり、別の旧ルータ実装を並存させるものではない。
詳細な操作と探索・追随の範囲は[配線仕様](routing.md)を参照。

## その他の操作

- `placement.py`：新規PCell配置時に選択中のWG系統を初期レイヤへ反映する。
- `save_hooks.py`：通常の保存操作へポートメタ情報の保存準備を接続する。
- `settings.py`：初回の表示既定値、新規レイアウトの表示範囲、数値設定の読書き。
- `process_operations.py`：宣言されたレイヤに対する補助図形除去・トレンチ生成。
- `trench.py`：実行時の幅指定と、元設計を変更しないトレンチコピー出力。
- `commands.py`：明示的なFlatten・ポート除去操作。

具体的なGeneral Photonicsの形状生成は`package/tech/GeneralPhotonics/pcells.py`に置く。
WorkbenchとPDKの境界は[責務の一覧](process-boundary.md)を参照。
