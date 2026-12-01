# プロセス定義JSON（schema_version 3）

process.jsonはプロセスの識別情報とレイヤ構成を定義する。
Workbenchのdatatype規約・動作設定・ライブラリ登録情報は記述しない。

```json
{
  "schema_version": 3,
  "id": "example-process",
  "version": "1",
  "layers": {
    "OPTICAL": {"type": "waveguide", "layer": 0},
    "ELECTRODE": {"type": "general", "layer": 20},
    "METAL_MARK": {"type": "general", "layer": 30}
  }
}
```

## 記述する情報
- schema_version: ファイル形式の版。整数3。
- id、version: プロセスの識別子と版。空でない文字列。
- layers: レイヤ名からtypeとlayerへの対応。レイヤ名にドットは使わない。
- type: Workbenchのレイヤ構成。waveguide、generalのいずれか。用途の分類ではない。
- layer: 整数0〜65535。プロセス内で重複させず、Workbench予約番号を使わない。

General Photonicsの部品群はWG0〜WG4、MET0〜MET2等の名前と種別を要求する。
これはその部品群の入力条件であり、Workbenchが全プロセスに要求する条件ではない。
別の部品群ではOPTICAL等の名前を使える。

## Workbenchが決める情報
| 種別 | datatype |
|---|---|
| waveguide | core=0、port=1、path=2、etch=3、noetch=4、slab=6 |
| general | core=0 |

generalは通常の描画レイヤ。金属、抵抗体、コンタクト、ビア等の用途は名前で区別し、別の型にしない。
コンタクトやビアは独立したgeneralレイヤを宣言し、部品がそれを参照する。datatype 5を自動追加する仕組みはない。
General Photonics版2ではRES_CONTを16/0、RESを18/0、MET0を20/0としている。
必要なビアがない現状では、未使用のビアレイヤをあらかじめ増やさない。

例えばOPTICALの番号が0なら、etchは0/3、noetchは0/4。
これらをJSONに列挙したり上書きしたりする機能は持たない。
システムレイヤもlayer_conventions.pyに定義する。番号100〜104、998、999を予約し、datatypeは9。
ルータ・ポート抽出・補助図形除去・トレンチ生成はこの共通規約を使う。

## PDKフォルダと読込み
PDKはプロセス定義・PCell実装・KLayout設定・表示設定をまとめる。
General Photonicsはpackage/tech/GeneralPhotonics/に全ファイルを置く。
pdk.jsonと同じフォルダにtech.lytを置くことを共通規約とし、PDKごとの__init__.pyは要求しない。

```json
{
  "schema_version": 4,
  "process": "process.json",
  "pcells": "pcells.py",
  "waveguide_defaults": {
    "width_um": 0.5,
    "bend_radius_um": 5.0
  }
}
```

これはpdk.jsonの例。形式版は4で、process.jsonの形式版とは独立している。
processとpcellsはpdk.jsonの位置から解決するファイルパス。
下位フォルダや、共有部品への`../shared/pcells.py`のような相対参照も指定できる。
持ち運ぶ場合は相対参照先もまとめて移す。
Technology名と既定DBUはtech.lytから読む。pdk.jsonのtechnology/dbu_umは廃止し、未知のフィールドとして拒否する。

```python
from photonic_workbench.pdk import load_pdk
from photonic_workbench.runtime import register_pdk

register_pdk(load_pdk(r"C:\design\my-pdk\pdk.json"))
```

load_pdkはJSONとtech.lytを読み、ファイル位置を解決する。PCellコードは実行しない。
register_pdkが指定されたPythonファイルを読み、必要レイヤを検証してライブラリを作る。
部品実装は`register_pcells(layout, process, layers, defaults)`で、渡されたレイアウトへPCellを登録する。
Libraryの生成・DBU設定・名前の登録はWorkbenchが担当する。部品側はLibraryを作成・返却しない。
入力と共通APIは[部品実装API](pcell-api.md)を参照。
必要なら`REQUIRED_LAYERS`（レイヤ名→種別）を宣言する。
入力検証とLayerInfo変換はWorkbenchが行い、PDKごとの初期化処理やlayer_infos関数を要求しない。
部品IDを別途register_recipe_familyへ登録する仕組みは撤去した。

PCellファイル内の`from .helpers import ...`は、そのファイルと同じフォルダのhelpers.pyを参照する。
読込み名をファイル位置ごとに分けるため、別PDKに同名のpcells.pyやhelpers.pyがあっても混同しない。
同じ実体のファイルは再利用する。PDKの定義やPythonコードを変更した場合は開発用KLayoutを再起動する。
この読込みは通常のPythonコードを実行するもので、外部依存物を同梱・固定する機能ではない。
Workbenchの必要版や設計の依存物を記録する仕組みは、まだ持たない。

PdkDefinitionはアプリケーションへの登録情報で、プロセス情報とは分ける。
Technologyからライブラリ名と設定の保存先を決める。
waveguide_defaultsは新規作成に使う標準寸法で、製造上の制限値ではない。
width_um・bend_radius_umは必須の有限正数。General Photonicsは0.5 µm・5 µmとする。
PCellの共通導波路幅・曲げ半径と配線の初期半径が同じ値を参照する。
GCの設計幅、Rib断面、MMI本体幅、結合ギャップ等の部品固有値はPCellに残す。
新規Spiralもこの共通値を使う（旧初期値は幅0.44 µm・半径10 µm）。
ポート間配線の幅は接続元ポート、手描き配線の幅は描いたPathから取得する。
配線バーの半径変更は配線操作用の上書きとしてTechnologyごとに記憶し、PCell初期値を変更しない。
既に保存された上書き値があればPDK初期値より優先する。
PDKの標準値を変える場合はこのJSONを編集して再起動する。配置済み・保存済みの明示パラメータは維持する。
トレンチ幅の初期値は2 µmで、Generate Trench Copyの実行時に指定する。

## Technologyと表示設定
tech.lytのlayer-properties_fileは、同じフォルダのGeneralPhotonics.lyp等を相対参照する。
KLayout標準の名前・DBU・入出力設定はtech.lytを使用し、Workbench独自に再定義しない。

Workbench用.lypの各表示項目は、数値ではなくプロセスから導出するレイヤ名をsourceに書く。
例えば、WG0の番号が123なら次のsourceは起動時に123/0へ変換される。
nameは表示ラベルであり、変更しても参照先は変わらない。

```xml
<group-members>
  <fill-color>#38761d</fill-color>
  <name>WG0</name>
  <source>WG0.core</source>
</group-members>
```

waveguideの補助レイヤはWG0.port、WG0.etch等、generalはMET0.core等、共通レイヤはsystem.text等で指定する。
KLayoutの.lyp形式の色・模様・グループを保持し、1つのlayer-propertiesリストを扱う。
追加したレイヤの表示指定がない場合は既定表示を追加する。未宣言名や数値sourceは拒否する。
削除・改名したレイヤを参照する表示指定も修正する必要がある。
この名前をGDSのレイヤ名として保存する必要はない。Workbenchが数値へ解決してからKLayoutへ渡す。

生成先はKLayoutの設定フォルダ内のphotonic_workbench/layers/<Technology名>.lyp。
生成物は正本ではなく、起動時に再生成できる。PDKフォルダには書き込まない。
Workbenchと一緒に読み込むことを前提とし、名前で参照する.lypだけを他の環境に渡しても数値レイヤへの対応は解決されない。

## まだ定義していないもの
材料・膜厚・エッチング深さ・最小寸法等の製造条件は、現時点でモデル化していない。
現在のGeneral Photonicsが持つプロセス固有データはレイヤ構成であり、製造条件を保証しない。
トレンチ生成は明示的に実行するWorkbenchコマンドで、物理的な工程順を表す定義ではない。

## 入力検証と旧形式
不明なフィールド、型違い、レイヤ番号の重複・範囲外・予約番号、未知の種別、重複JSONキーを拒否する。
旧形式のrouting、annotations、cleanup、mask_steps、defaults等も受け付けない。
廃止したmask/generic/metal/resistor型も受け付けない。抵抗コンタクトは独立宣言が必要。
process.jsonのschema_version 1/2、pdk.jsonのschema_version 1/2/3の読込みや旧APIの互換ラッパーは撤去し、対応表を推測する処理も持たない。
