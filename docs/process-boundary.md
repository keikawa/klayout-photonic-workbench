# Workbench・プロセス・PDKの分担

共通規約までプロセスごとの自由設定にしない。

| 所有者 | 責務 |
|---|---|
| Workbench | レイヤ種別とdatatypeの意味、システムレイヤ、ポート・部品情報の表現、共通の設計操作 |
| プロセス定義 | プロセスの識別情報、使用するレイヤの名前・種別・番号 |
| PCell実装 | 具体的形状、部品パラメータ、端子と内部経路、必要レイヤ、渡されたLayoutへの部品登録 |
| Technology設定 | KLayout上の名前・既定DBU・入出力設定・表示ファイル参照（tech.lyt） |
| 表示設定 | レイヤ名による色・模様・グループ指定（.lyp） |
| PDK定義 | Technology・プロセス・PCellファイルの組合せ、共通導波路の幅と曲げ半径の初期値 |
| 操作設定 | 配線半径・クリアランス・トレンチ生成幅など、その操作で使う値 |

## PDKの構成

General Photonicsは`package/tech/GeneralPhotonics/`にプロセス定義・29個のPCell・
Technology・表示設定をまとめたサンプルPDK。
PDKごとの`__init__.py`や起動コードは不要。共通ローダが相対パスを解決し、
`register_pcells(layout, process, layers, defaults)`を呼んで部品を登録する。
同じ名前のPCellファイルでも読込み場所ごとに分離し、相対importを使える。

WorkbenchがLibraryの生成・DBU設定・Technologyとの関連付けを担当する。
具体的部品にはTechnology名・設定キー・ライブラリ名を渡さない。
配線ルータ・ポート・抽出処理はPDKに複製しない。
APIの詳細は[部品実装API](pcell-api.md)、入力形式は[プロセス定義JSON](process-json.md)を参照。

## レイヤとTechnology

レイヤ番号の正本は`process.json`。型は`waveguide`と`general`の2種類。
waveguideはcore/port/path/etch/noetch/slabのdatatypeをWorkbenchの規約から導出し、
generalはdatatype 0だけを使う。金属・抵抗・コンタクト・マークも独立したgeneralレイヤで宣言する。
システムレイヤはWorkbenchが所有する。補助図形の削除は宣言された補助レイヤだけに限定する。

配線・抽出・トレンチの対象はwaveguideという型から決まり、WG0〜WG4という固定数ではない。
General Photonicsの具体的部品群には所定のレイヤ名・型の要求があるが、共通基盤の要件とは分ける。
レイヤ選択可能な光学PCellをgeneralへ描く場合、導波路用ポートは生成しない。

`.lyp`のsourceは`WG0.core`等の名前を参照し、色・模様を保ったまま番号を解決する。
表示用ファイルは利用者設定フォルダへ生成する。存在しないレイヤ名の参照は拒否する。
`tech.lyt`と同名のTechnologyが既に登録されていて内容が異なる場合、黙って流用しない。
Technology未指定時は標準PDKを使い、未登録TechnologyへのWorkbench操作は拒否する。

## 操作と情報の保存

PDKのwaveguide_defaultsが共通PCell寸法と新規配線半径の初期値を持つ。製造保証値ではない。
配線幅はポート／Pathから取得し、配線バーの半径は操作用の上書き値として記憶する。
半径・クリアランスは配線バー、トレンチ幅は出力実行時、新規表示範囲はKLayout標準のNew Layoutで扱う。

ポートはµm単位の共通APIで生成し、KFactory v3のメタ情報と専用レイヤの表示補助を持つ。
通常のSave/Save As/Save AllでWorkbenchライブラリのメタ情報を保存先へ同期する。
部品情報と内部経路はPCellが定義し、接続抽出・計測・簡易チェックが利用する。
配列・階層の抽出は対応する。配列端子への配線追随などには別の制限があり、[配線仕様](routing.md)を参照する。

## 保証しない範囲

プロセス定義は材料・膜厚・製造条件や複合断面のモデルではない。
相対パスはローカルのまとまりを保つが、Workbenchや外部依存物の版固定・同梱は行わない。
旧ライブラリ名を参照する設計の自動移行は行わない。
公開用サンプルPDKに非公開の研究用部品は同梱しない。
配布用コピーの検証は`launch-dev.ps1 -Check -Packaged`で実行する。
