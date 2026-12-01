# KLayout Photonic Workbench

PhotonicsKitをベースにしたKLayout用のフォトニック設計環境。
汎用PDK **General Photonics** を同梱しています（0.23.0）。

## 導入
KLayoutを終了し、配布ZIPをKLayoutの設定フォルダ内の`salt/`へ展開します。
Windowsの標準設定なら、配置は次のようになります。

```text
%USERPROFILE%/KLayout/salt/klayout-photonic-workbench/grain.xml
```

ソースから導入する場合は、`package/`の中身を同じ`klayout-photonic-workbench/`へコピーします。
KLayoutを編集モードで起動すると、WorkbenchとGeneral Photonicsが読み込まれます。

既存の設定と分けて試す場合は、ソース内の`launch-dev.cmd`を実行します（Windows）。
実行ファイルを指定する場合は環境変数`PWB_KLAYOUT_EXE`を使います。

## 利用
- 新規レイアウトのTechnology: **GeneralPhotonics**。
- PCellライブラリ: **GeneralPhotonics_PCells**（29個）。
- 新規PCell配置では、レイヤ一覧で選択中のWG coreレイヤを使用します。リブ／グレーティングのスラブとポートも同じWG系統になります。既存配置の再生成やPythonからの生成には選択レイヤを使いません。
- WG*_PATH上のPathを元と同じ方式で滑らかな導波路へ自動変換します。
- **Tools → KLayout Photonic Workbench**:
  - Draw Waveguide（ポート間配線）
  - Measure Path Length（ポート間の物理長・経路内訳）
  - Check（未接続端・接続不整合の簡易チェック）
  - Extract（部品一覧・光ネットリスト・診断）
  - Generate Trench Copy（実行時にトレンチ幅を指定）
  - Flatten Instances and Remove Helpers
  - About / Environment

上部の **Waveguide** 描画ツールで、レイアウト上の始点ポートをクリックし、終点へ
マウスを近づけると配線をプレビューします。終点クリックで確定し、そのまま次の接続を続けられます。
**Mode** は **Manhattan**（水平・垂直を主体に整える）、**Shortest**（曲線長を短くする）の順です。
Manhattanでも局所的なS字と端点接続には任意角を使います。
未選択時の **New route** では **Radius [um]** が新規配線の半径です。
幅とレイヤは接続元ポートから決まります。
モード・半径は接続途中にも変更でき、プレビューに反映されます。

既存配線の本体または内部ガイドPathを一本選ぶと **Selected route** に切り替わり、
**Mode / Width [um] / レイヤ / Radius [um]** でその一本を編集できます。
Modeはその配線のFollow/Shoveに使う保存値です。変更時に現在の経路を引き直すことはなく、次の追随から使います。
幅・レイヤの編集欄は、既存の配線を選択したときに表示します。
レイヤは実形状・ポート・ガイドをまとめて変更し、新規配線の既定値は変えません。
各変更は一度のUndoで戻せます。複数選択、配列、子セル内の配線の編集には対応しません。
子セル内の配線はその親セルへ入って編集してください。頂点の移動は従来どおりPartialを使います。
Escで未確定の接続を取り消し、もう一度Escで選択ツールへ戻ります。確定後は通常のUndo/Redoが使えます。

同じ物理レイヤ・幅の光ポートを、指定半径の円弧と直線でつなぎます。
小さな段差や任意角の接続に対応し、自己交差・同じcoreレイヤ上の部品や既存配線への衝突を避けて候補を選びます。
**Follow** は部品Move後の接続追随、**Shove** はPartial／Move確定時の隣接配線の押し出しです。
**Protect route** で選択した配線を自動移動の対象から外せます。編集と配線修正は一回のUndoで戻ります。
配線長の注釈とプレビューの長さ表示は小数1桁です。注釈は端点を避け、長い区間の脇に配置します。内部の長さ計算・保存値は丸めません。
確定した配線は従来のPath付きPCellです。手描きPathの自動変換も同じ既定半径を使用します。
[操作と対応範囲](docs/routing.md)を参照してください。

General Photonicsの **WG_Cross** は、上下左右の4楕円を重ねた水平・垂直の4ポート部品です。
幅`width`、楕円の半軸`a`・`b`、中心ずらし`offset`、端子間長`length`を指定でき、
選択したWGレイヤへ配置できます。
通過経路は1↔2と3↔4で、ネットリスト抽出・ポート間計測・中心線表示に対応します。

上部の標準ボタンの右側に **Waveguide / Path Length / Check / Extract** をまとめています。
**Path Length** で始点・終点のポートをクリックすると、接続された経路をハイライトし、
右のパネルに総長を大きく表示し、その下に「部品・ポート・長さ」の表を表示します。
導波路からデバイス内部まで同じ中心線で表示し、MMIなどの分岐では選んだ経路だけを示します。
複数経路がある場合はパネルで選択します。次のポートクリックで新しい計測、Escでクリア、もう一度Escで終了します。

直線・テーパ・曲げ・配線に加え、MMI・方向性結合器・リング等のポート間基準長も合計します。
PCell内のアクセス導波路、テーパ、曲げ、端点のスナップ補正を含みます。表示は小数1桁です。
[部品側の長さ定義](docs/pcell-api.md#経路長計測0183)を参照してください。

**Check** は未接続の光ポートと接続不整合を一覧にし、該当端点をまとめてハイライトします。
行を選ぶとその箇所に絞って拡大し、**Highlight all** で全件が見える表示に戻れます。
未接続は青の確認箇所、幅不一致や接続先の重複などは赤で表示します。
宣言済みの外部ポートは未接続から除き、不整合の端点を重複して列挙しません。
編集後は **Check again** で更新します。ポート情報がなく検査できない箇所は **Not checked** と表示します。
判定はExtractと共用し、レイアウト図形・接続・Undo履歴は変更しません。

上部の **Extract** または **Tools → KLayout Photonic Workbench → Extract** で、
現在表示しているセルから部品・接続・診断を一度に抽出します。
**Netlist JSON**、**Component list CSV**、**Extraction report JSON** を選んで保存できます。
部品・導波路のパラメータはそのまま保持し、光ポートの一致から接続を求めます。
エラーがある場合はネットリスト保存を無効にし、原因を含むレポートと部品一覧は保存できます。
これはポートに基づく光回路抽出です。マスク図形のDRC、電気配線抽出、シミュレータ専用デッキ生成は含みません。
[出力仕様と対応範囲](docs/pcell-api.md#ネットリスト抽出0170)を参照してください。

通常のSave / Save As / Save Allで、ライブラリPCellのポートメタ情報も保存します。
PCell・ルータの生成時に同じadd_port呼出しから情報と専用datatype上の表示を作り、読取りはメタ情報を優先します。
元ライブラリがない環境でも、保存ファイルから名前・位置・幅・接続レイヤ等を読み出せます。
KFactory v3の形式を使いますが、KFactory 3.5.0は奇数DBU幅の対称断面を拒否するため、全ての部品を無変換で読めるわけではありません。
詳細とスクリプト保存の入口は[部品実装API](docs/pcell-api.md#保存と読取り)を参照してください。

フラット化・ポート削除は設計を変更する操作です。対象のポートメタ情報も削除します。
General PhotonicsではPhotonicsKitのレイヤと部品を出発点にしています。新規の検証用設計で使用してください。
旧ライブラリ名を参照する既存設計の自動移行は行いません。

## 開発・検証
PowerShellで次を実行します。設定・Packageの探索先は開発用に分離されます。

```powershell
.\launch-dev.ps1 -Check -Packaged
```

ソースは`package/`、操作・PDK仕様は`docs/`、検証は`tests/`にあります。
検証用の設定・ログ・生成物はGit管理外の`.dev/`に保存します。

## PDK定義の編集
具体的な値は[process.json](package/tech/GeneralPhotonics/process.json)にあります。Pythonを書かずにプロセスのレイヤ構成を編集できます。datatypeやポートの表現はWorkbench側で決まります。形式と読込み方法は[プロセス定義JSON](docs/process-json.md)を参照してください。編集後は開発用KLayoutを再起動します。

## 実行構造
旧マクロの動的読込みと共有辞書を撤去し、通常のPythonモジュールへ置き換えました。[実行モジュールと責務](docs/runtime-modules.md)を参照してください。形状生成は継承しています。

## 基盤と付属PDK
Workbenchがレイヤ種別・datatype・ポート表現などの共通規約と、配線・抽出・出力操作を持ちます。
General Photonicsは標準プロセスと29個のPCell群を提供します。
プロセスJSONはレイヤの名前・種別・番号を宣言し、配線表や注釈表を列挙しません。

```json
"WG0": {"type": "waveguide", "layer": 0}
```
この指定からcore=0/0、port=0/1、path=0/2、etch=0/3、noetch=0/4、slab=0/6が決まります。
金属、抵抗体、コンタクト、マーク等はgeneral（datatype 0のみ）を使います。型はwaveguideとgeneralの2種類です。

PDKの`pdk.json`にある`waveguide_defaults`が、共通PCell寸法と配線の初期半径を決めます。
General Photonicsは幅0.5 µm・曲げ半径5 µmです。ポート間配線の幅は接続元ポート、手描きはPathから取得します。
新規配線の半径は配線バーで上書きでき、前回の値を記憶します。この操作ではPCellの初期値を変更しません。
PDKの標準値を変える場合はJSONを編集して再起動します。保存済みの部品・配線寸法は維持します。
Spiralの新規初期値も共通値に揃えました（従来は幅0.44 µm・半径10 µm）。
PDKのTechnologyや使用する部品群は登録側で扱います。
トレンチ幅はGenerate Trench Copyの実行時に指定します。トレンチ幅はPDKごとに前回成功した値を記憶します。
現在のプロセス定義はレイヤ構成のモデルであり、材料・膜厚等の製造条件を保証するものではありません。
[責務と制約](docs/process-boundary.md)、[JSONと登録方法](docs/process-json.md)を参照してください。
process.jsonはschema_version 3、pdk.jsonは4です。旧開発版の形式や登録APIの互換処理は設けていません。

General Photonicsのプロセス版は2です。抵抗コンタクトを旧18/5から独立したRES_CONT（16/0）へ変更しました。
番号はプロセスJSONで変更できます。抵抗体RES（18/0）と別々に指定します。
旧版のマスク出力とレイヤ割当てが異なるため、原本比較ではこの1箇所を明示的に対応づけて形状を比較します。
レイヤ選択可能な光学PCellをgeneralへ描く場合、導波路用ポートは生成しません。

General PhotonicsのPDKはKLayoutのTechnologyフォルダにまとめます。

```text
package/tech/GeneralPhotonics/
  tech.lyt              # Technology名・既定DBU・入出力設定・表示ファイル参照
  GeneralPhotonics.lyp   # レイヤの名前による表示指定（色・模様・グループ）
  process.json          # プロセスの識別情報とレイヤ構成
  pcells.py             # 29個のPCell実装
  pdk.json              # process.json・pcells.pyへの相対参照、共通導波路の初期値
```

TechnologyはPDKの一部です。PDKごとに同じフォルダの`tech.lyt`を読み、名前やDBUをJSONへ重ねて記述しません。
`.lyp`のsourceは`WG0.core`等の名前を使い、Workbenchがプロセス番号へ解決します。
`process.json`で番号を変更して再起動すると、形状と表示の両方に反映されます。
生成した数値入り`.lyp`はKLayoutの設定フォルダ配下に置き、配布元PDKを書き換えません。

Workbenchの初回起動時は編集グリッドを1 µmに設定します。その後はKLayoutが保存した利用者の選択値を保持します。DBUは変更しません。
表示は原点の軸を点線、格子を細かな点線とし、スケールを表示します。KLayoutの自動間引きを使用するため、縮小時の格子間隔は編集グリッドより広くなります。
表示設定も一度だけ適用し、その後の利用者の変更は保持します。
Technologyの候補一覧と候補外の場合の既定値は引き続きtech.lytで管理します。

階層表示の初期深さは999とし、新規作成直後に配置したPCellの内部も表示します。
ライブラリ欄の初期選択はGeneralPhotonics_PCellsです。
これらの既定値も一度だけ適用し、その後の保存済みKLayout設定は上書きしません。
KLayout 0.30.7には手動で選択したライブラリを設定へ保存しない不具合があり、
別ビューや再起動・設定の再適用時は初期ライブラリに戻ることがあります。

新規レイアウトの初期表示は原点を中心とした100 µm四方を収める範囲です（実際の縦横比は画面に合わせます）。
File → New Layout の **Initial window size** で、そのレイアウトの値を指定できます。
既存ファイルの読込み・保存済みセッション・編集中の表示範囲は変更しません。

各PDKの`__init__.py`や読込み関数は不要です。Workbenchが共通処理で読み込みます。
部品実装の入口は`register_pcells(layout, process, layers, defaults)`です。[部品実装API](docs/pcell-api.md)を参照してください。
`pdk.json`は部品群のグローバルIDではなく、使うPythonファイルを指定します。
別PDKと部品を共有する場合も相対パスで参照できます。
フォルダを移しても参照先を保てますが、Workbench自体や外部Python依存物の固定・同梱は未実装です。


## ライセンス
本リポジトリのWorkbench、同梱General Photonics、文書・表示素材は[MPL-2.0](LICENSE)で提供します。
Author: Keisuke Kawahara
