# 部品実装API（0.22.0）

## PDKの入口

```python
def register_pcells(layout, process, layers, defaults):
    # 部品クラスの定義
    # ...
    layout.register_pcell("部品名", 部品クラス())
```

- layout: Workbenchが生成し、tech.lytのDBUを設定済みのライブラリ用pya.Layout。
- process: レイヤ構成・プロセス識別情報。Technologyやアプリケーション設定は含まない。
- layers: `WG0.core`、`WG0.port`、`system.text`等からpya.LayerInfoへの対応。
- defaults: pdk.jsonのwaveguide_defaults。width_umとbend_radius_umを持つ変更不可の値。共通導波路のPCell初期値に使う。

部品側は形状・パラメータ・使用レイヤ・ポートを定義する。必要なレイヤ名と種別はREQUIRED_LAYERSで宣言する。
Libraryの生成、DBU設定、ライブラリ名での登録、Technologyとの関連付けはWorkbenchが担当する。
戻り値は不要。静的セルも渡されたlayoutへ作成できる。

General Photonicsは登録関数内のクラスからlayersとdefaultsを参照する。プロセスごとに独立した対応を保持するためで、共有グローバル変数の書換えは行わない。

## ポートの書込み

```python
from photonic_workbench.ports import add_port

add_port(cell, "1", pya.DPoint(10, 20), 90, 0.5,
         layers["system.text"], layers["WG0.port"])
```

位置はµm単位のpya.DPoint。幅とpath_lengthもµm単位。
DBU単位のPointや任意のx/y付きオブジェクトは受け付けない。必要な換算は呼出側で明示する。
text_layerとpath_layerにはKLayoutが扱うLayerInfoまたはそのLayout内のレイヤインデックスを渡す。
path_lengthはキーワード引数で、省略時0.5。戻り値はない。

角度は+xから反時計回りのdegで、部品から外へ出る接線方向を指定する。
関数は部品形状から方向を推測しない。同梱PCellと配線PCellは0.13.1でこの規約へ修正した。
専用datatype上の表示用Pathも同じ方向になる。形状そのものは変わらないが、端点順序と抽出結果のangle_degは外向きに変わる。
メタ情報のinfoにはpwb_direction="outward"を記録する。古い静的Workbenchセルは描画ツールで自動補正せず、PCellの再生成を求める。
PDK側でadd_portを呼ぶ際も、外向きの値を与える。グレーティングの自由空間側はport_type="vertical"とし、平面導波路の接続対象から除外する。

## 保存と読取り

add_portはKLayoutのLayoutMetaInfoへKFactory v3形式を書き、従来の専用datatype上のText/Pathも表示用に生成する。
番号は端子から少し部品側へ戻し、導波路から離して置く。脇へずらす側は同じ物理レイヤの部品形状の中心側とし、中央の端子では上側（縦なら右側）に揃える。文字サイズはポート幅によらず0.5 µm。回転・反転時も部品と一緒に変換する。
接続対象レイヤはportと同じlayer番号のcore（datatype 0）。process.jsonの追加項目やKFactory依存は不要。
port_typeはキーワード引数で省略時optical。ポートの幅・座標はセル局所座標で保存する。

PCellを再生成する際は、形状生成の冒頭でclear_port_metadata(self.cell)を呼ぶ。
KLayoutはPCellの図形を消してから再生成するが、メタ情報は自動で消さないため、ポート数が減る・ゼロになる場合にもこの呼出しが必要。
同梱の全PCellとルータでは実施済み。

```python
from photonic_workbench.ports import add_port, clear_port_metadata, read_ports

# produce_implの冒頭
clear_port_metadata(self.cell)
# 続いて形状・ポートを生成する

# ローカル座標のPort（name, trans, width, layer, port_type, info）を読む
ports = read_ports(cell)
```

read_portsはライブラリ参照を生成元まで解決し、生成元のDBUからµmへ換算する。
抽出器はメタ情報を優先する。旧GDSには従来のPath/Text読取りを残す。
0.17.0以降、抽出結果のlayer欄も接続対象の物理レイヤを指す。表示用Pathのp1/p2、raw JSON、重複するinstance_path欄は出力しない。angle_degは外向き。

Workbench起動時に標準Save / Save As / Save Allアクションへ保存前処理を接続する。
現在のビュー内の全CellView（Save Allでは全ビュー）について、登録済みWorkbenchライブラリの参照セルだけを同期する。
配置先のDBUへ幅を換算し、セル情報とそれが参照する断面・レイヤ定義を一緒に出力する。古いポートと未使用のWorkbench断面定義は整理する。
再インストール時には購読を付け替え、uninstall時に解除する。独自の保存メニュー・監視タイマーは追加しない。

Pythonからの直接書込みはGUIアクションを通らないため、同じ準備関数を呼ぶ。

```python
from photonic_workbench.runtime import prepare_save
prepare_save(layout)
layout.write("design.gds")
```

保存設定でwrite_context_info=Falseを明示した場合はメタ情報を保存しない。この設定は上書きしない。
Flatten Instances and Remove Helpers、トレンチ出力は対象セルのポート情報も消す。
ライブラリ参照セルへの明示的なポート削除は、保存時に生成元から復活しないようセルの削除指定を保持する。
通常のKLayout Flattenは子ポートを親へ自動集約しない。依存ライブラリのコード・実行環境を同梱する機能ではない。

KFactory 3.5.0で通常のSave/Save As/Save All出力を読み、値が一致することを確認した。
ただし対称断面は幅が偶数DBUであることを要求し、既存部品の奇数DBU幅を含むファイルは拒否する。
Workbenchは幅やDBUをその制約へ合わせて変更しない。全29部品の情報保持は、PDKを登録しない別KLayoutプロセスで検証する。
OASIS自体にも奇数DBU幅のPathを保存できない制約があるため、同梱全29部品の保存検証はGDSを使用する。

## 部品情報の書込み

```python
from photonic_workbench.component_records import add_component_record

add_component_record(cell, layers["system.comprec"], "WG_Straight", ["WG0"],
                     {"width": 0.5, "length": 10})
```

部品側は記録するパラメータとdomainを選ぶ。共通処理が既存COMPREC v1のJSON・Textへ変換する。
通常のJSON値に加え、LayerInfoはlayer/datatype文字列、Point/DPointはx/y、Box/DBoxは座標辞書として保存する。
この変換自体は単位を変更しない。未対応の型を暗黙に文字列化せずTypeErrorとする。

LayerInfoからdomain列を求める場合は、component_domains(layer_infos, domain_by_layer)を使える。
domain_by_layerは(layer, datatype)からdomain名への対応。順序を保って重複を除き、対応のない番号は従来のL<layer>D<datatype>表現にする。
具体的にどのレイヤをどのdomainへ対応させるかは呼出側が決める。General Photonicsの従来の対応範囲は変更していない。

## 撤去した入口

create_library(pdk, layers)、add_portへのlayout/DBU引数、整数Pointの暗黙換算、parameter_valueの個別呼出しを撤去した。
部品側とルータ側の呼出しをすべて更新済み。旧形式への互換ラッパーは持たない。
0.22.0ではpdk.jsonを形式版4、登録入口を4引数へ更新した。process.json、部品名・パラメータ名、COMPRECの保存形式は維持する。


## ネットリスト抽出（0.17.0）

Workbenchはレイアウトの部品情報とポートを読み、モデルライブラリやシミュレータに依存しない
光回路の接続を出力する。COMPRECを持つセルを一つの論理部品として扱い、その内部は二重計上しない。
COMPRECを持たない親セルを再帰的に展開し、配列の全要素、任意角、反転、拡大率を反映する。
出力回路は部品レベルでフラットだが、component_idに配置階層を残す。レイアウト自体は変更しない。

- 接続候補は同じ物理レイヤ・datatypeのopticalポート。位置と幅の許容差はレイアウトの1 DBU、
  接線方向の許容差は0.001度。ユーザー設定の距離で隙間を埋める処理ではない。
- 二つの端点が適合した場合だけ接続し、三つ以上の重複・同名ポート・幅不一致等は診断する。
- 交差・近接・結合器内部の物理挙動は図形から推測しない。追随配線用の履歴プロパティには依存しない。
- 導波路も独立した部品として残し、実長を含むCOMPRECのparamsを丸めずに保持する。
- 未接続端子はopen_portsへ残す。外部入出力に勝手に昇格させない。
  抽出ルートセルに明示したポートだけをexternal_portsとして内部の端子へ対応付ける。
- verticalポートは平面上で自動接続しない。電気等のその他のポートも保持するが、接続抽出対象外として警告する。
- COMPRECのないポート付き静的末端セルはセル名の部品として記録し、パラメータがないことを警告する。
  部品定義の外に残る導波路core図形、壊れたメタ情報、フラット化等による複数COMPRECはエラー。
- メタ情報のない旧GDSのヘルパーは部品一覧として読めるが、有効なネットリストとしては出力しない。
  PCell再生成またはポートメタ情報の付与が必要。方向・名前・ポート種別を図形から保証できないため。

### JSON v1

`schema_version=1`、`connectivity="optical"`。`top_cell`、`process`（id/version）、`dbu_um`、
`connection_tolerance_um`、`units`、`components`、`nets`、`open_ports`、`external_ports`、
`diagnostics`、`valid`を持つ。

componentsにはcomponent_id、component（種類名）、cell、domains、version（部品記録形式）、
params、placement、comprec_position、portsを保存する。
portsはname、port_type、layer（layer/datatype）、center（x/y）、width、angle_deg、domain、sourceを持つ。
座標・幅は抽出ルート座標系のµm、角度は度。paramsは元レシピの値・単位を変更しない。
拡大配置でもparamsを勝手に換算せず、placement.magnificationを記録し警告する。

netsはnameとportsの配列。端子参照は`{"component": component_id, "port": ポート名}`。
open_portsも同じ参照形式。external_portsはルートで宣言されたポート情報にconnection参照を加えたもの。
エラー時のレポートでは未解決のconnectionはnullになる。
component_idのセル名はURLエスケープし、配置順番号と配列要素番号を添える。
同じレイアウトからの繰返し抽出は同じ結果になる。設計編集・セル名変更をまたぐ永続UUIDではない。

validは抽出エラーがないことを表す。DRC合格やシミュレーション可能性を保証するものではない。
未接続端子は通常の状態として一覧化する。`diagnostics`はseverity/code/messageと対象部品・端子を持つ。
Netlist JSONはエラー時に保存不可。Extraction report JSONは同じ構造でvalid=falseの結果も保存できる。
CSVは部品一覧でありネットリスト形式ではない。params/placement/portsはJSON欄として全値を保持する。
各形式は一時ファイルへ書き終えてから置換するため、失敗で既存ファイルを途中まで上書きしない。

```python
from photonic_workbench import runtime
from photonic_workbench.netlist import write_export

result = runtime.current_runtime().extractor.netlist(layout, top_cell)
write_export(result, "design.netlist.json")       # エラーがあればValueError
write_export(result, "design.components.csv", "components")
write_export(result, "design.extraction.json", "report")
```

抽出処理、接続判定／書出し、GUIの三つに分ける。新しい外部形式は同じ抽出結果の書出しとして追加する。
現時点ではJSON/CSVのみ。モデル名・端子展開・モデルパラメータの仮定を伴うSPICE等のデッキは出力しない。


## 新規PCellの配置レイヤ（0.17.1）

WorkbenchライブラリのPCellを標準Instance操作（ライブラリからの配置を含む）で新しく置くとき、
選択中のWG coreレイヤを初期配置レイヤへ反映する。
単一WG系統のTypeLayerパラメータを持つ部品を対象とし、coreだけでなくslab等のdatatypeも保って同じWG番号へ対応付ける。
複数のWG系統を既定値に持つ部品、電極等のgeneralレイヤ部品、core以外のレイヤを選択している場合は自動変更しない。

KLayoutのEditorHooks.begin_create_instancesを使用し、プレビュー生成前に新規配置のパラメータだけを更新する。
生成レシピ内でGUIの選択状態を参照しない。既存配置の編集、再生成、Pythonからのcreate_cellは従来どおり明示パラメータと既定値で決まる。
PCellの幅・長さ等、レイヤ以外の設定はそのまま保つ。選択レイヤを変えて続けて配置する場合も次の配置へ反映する。
レイヤ選択の常時監視・タイマー・独自配置ツールは追加しない。

GC_Focusing、GC_Focusing_Elliptic、WG_StraightRibは、これまでポートがWG0に固定されていた。
ポート表示用レイヤとメタ情報を実際の主導波路レイヤへ合わせるよう修正した。


## 経路長計測（0.18.3）

部品の通過関係とポート間の長さはPCell/PDKが定義し、Workbenchは既存の光ネットリストで経路を追跡・合計する。
COMPREC v1の省略可能な`paths`を使用する。追加のレイヤやプロセス定義項目は不要。
抽出結果の各componentにもそのまま保持する。paramsのlengthを推測して転用しない。

```python
add_component_record(cell, record_layer, "Straight", ["WG0"], params,
    paths=[{"ports": ["1", "2"], "kind": "waveguide", "length_um": 20.0}])
# MMI等もポート間の基準長を明示し、合計に含める。
# paths=[{"ports": ["1", "2"], "kind": "component", "length_um": reference_length},
#        {"ports": ["1", "3"], "kind": "component", "length_um": reference_length}]
```

- portsはセル内のopticalポート名2個。定義は双方向に使う。重複・存在しない端子を拒否する。
- kindはwaveguideまたはcomponent。どちらのlength_umも同じように合計する。
  長さはセルローカル座標系のµmで有限・非負。数値は全精度で保存し、表示だけ小数1桁にする。
  配置の拡大率は集計時に一度だけ掛ける。回転・反転・階層・配列に対応する。
- 同梱PDKの直線、テーパ、円弧、矩形スパイラル、S字、エッジカプラ、Bragg、リブは中心線長。
  円弧は設計円弧長、cos S字は生成時の中心点列の長さ。S字のスナップ補正直線も含む。
- MMI1x2/2x2は本体の軸方向長 + 入出力テーパ + 入出力アクセス部の長さ。
  アクセス部は実際に描画するS字または90度円弧と、スナップ補正の直線を使う。
  本体内の斜めの光線やモードごとの伝搬経路は仮定せず、各公称ポート対にこの基準長を割り当てる。
- 方向性結合器は結合部長 + 両側のアクセス部。
- リング/レーストラックのthroughはバス導波路長。dropは結合部中央で移るとした一回通過の基準長で、
  両側アクセス + バスとdropの半結合部長 + リング半周を合計する。
  繰り返し周回や共振による遅延はこの幾何学的ルーラーには含めない。
- length_um=nullは未定義。未定義区間がある経路は総長を「—」とし、表の該当する長さも「—」にする。
  既知部分の小計を総長として表示しない。paths未定義/空の場合、内部接続を作らない。
  古い静的GDSや独自PCellには、部品再生成または明示的なpaths定義が必要になる。
- 経路は部品を一度だけ通る単純経路。MMI内の複数の通過関係を連結して架空の経路を作らない。
- 複数経路を勝手に最短へ決めない。最大32候補・20,000探索状態で打ち切り、打切りは画面に明示する。
- 接続抽出にエラーがある場合は計測を停止する。古い結果はクリアする。
- 表示は総長とComponent / Ports / Lengthの表。説明文・パラメータ列挙・常時の注意書きは出さない。
  階層名は部品名のツールチップに置く。経路候補欄は複数経路の場合にだけ表示する。
- 各pathに省略可能な`trace`を指定できる。ポート対の順序で並べたセルローカルµm座標の
  直線・円弧を描画用Markerにする。逆向きの探索では順序と円弧の向きを反転し、配置変換を掛ける。
  `{"line": [[x0,y0],[x1,y1],...]}`（2点以上の折れ線）または
  `{"arc": [cx,cy,r,start_deg,sweep_deg]}`のリスト。
  円弧の角度は度、正は反時計回り。座標は有限、半径は正、sweepの絶対値は360以下。
  空のtraceや不正な形式は拒否する。円弧は表示時だけ点列化し、保存データは小さく保つ。
- 同梱MMI、方向性結合器、リング、レーストラックはポート対ごとのtraceを持つ。
  本体内はMMIの入出力位置間・結合部中央間の対応を示す表示線であり、
  この表示線の距離からlength_umを再計算しない。基準長の式は上記の定義に従う。
- 同梱の導波路PCellとルータも生成時に中心線を記録する。直線・テーパ・リブ・Braggは軸線、
  曲げ・スパイラルは生成に使用した直線と円弧、cos S字は生成時の中心点列を使う。
  ルータは編集用Pathではなく、生成した曲げ（手動配線で半径を縮めた場合も含む）を記録する。
- 導波路とデバイス内部は同じ色・画面上の線幅で表示する。輪郭や部品全体を着色する処理は持たない。
  traceがない古い静的セルは長さの計測のみ可能で、表示線を推測しない。
  計測結果表示中は無関係なポート枠を消す。
- 表示用Markerだけを使い、マスク図形・注釈・Undo履歴には変更を加えない。

pathsはCOMPRECテキストと一緒にGDS/OASISへ保存される。ライブラリなしでも、ポートと部品境界が
保存されていれば読み取れる。平坦化で部品境界を失った図形からの経路復元は行わない。

`path_length.py`が検証・探索・集計、`path_traces.py`が表示線の汎用幾何処理、
`measurement_ui.py`がポート選択・経路表示を担当する。
プロセス固有の部品名や長さの式は共通側に持たせない。群屈折率や位相・群遅延の計算は含まない。


## 楕円型交差 WG_Cross（0.19.2）

上下左右に1個ずつ、中心をずらした4楕円と、水平・垂直の直線導波路を重ねる。
右側の楕円は((x-offset)/a)²+(y/b)²=1で、これを90度ずつ回転して他の3個を作る。
1つの楕円をDBUへ丸めてから整数座標で回転し、4方向の対称性を保ってRegionを統合する。
0.19.0の中心共有・±45度の2楕円構成は撤去した。

| パラメータ | 意味 | 既定値 [µm] |
|---|---|---|
| width | 端子部の導波路幅 | 0.5 |
| a | 各楕円の長半軸 | 3.6 |
| b | 各楕円の短半軸 | 1.0 |
| offset | 交差中心から各楕円中心までの距離 | 2.76 |
| length | 向かい合うポート間の距離 | 20.0 |

layerとportsも指定可能。寸法は有限値で、0 < width <= 2*b <= 2*a、0 < offset < a、
length >= 2*(a+offset)を満たすこと。最後の条件でポートを楕円の外の一定幅部分に置く。
H=length/2とすると、ポートは次の位置に置く。既定は±10 µmで1 µmグリッド上。

| ポート | 座標 [µm] | 外向き角度 [deg] | 通過先 |
|---|---|---|---|
| 1 | (-H,0) | 180 | 2 |
| 2 | (H,0) | 0 | 1 |
| 3 | (0,-H) | 270 | 4 |
| 4 | (0,H) | 90 | 3 |

pathsはcomponentの2経路で、各基準長はlength µm。各軸の中心線をtraceに記録する。
交差中央で別方向へ曲がる経路は定義しない。通常の部品境界・ポート接続・内部通過関係で抽出する。
ports=Falseや光導波路以外のレイヤでは光ポートとpathsを出さない。
光学性能の最適化や損失・クロストーク値はこの形状定義には含まない。

## 配線部品の表示名（0.19.0）

配線PCellの表示名はPolygonWG(R=...)、COMPREC/抽出/計測表のcomponent名はPolygonWG。
既存ファイル内のパラメトリック参照を維持するため、KLayoutへ登録する保存用キーPolygonWG_v10は変えない。
互換用の重複クラスやライブラリは追加しない。半径・ガイドPath・追随編集も同じ宣言を使用する。
