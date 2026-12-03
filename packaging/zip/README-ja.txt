墨消しスタジオ（Sumikeshi Studio）配布用パッケージ

スキャンした帳票（PDF・画像）から、様式で決めた欄を墨消ししたPDFを作るアプリです。
Python と必要なライブラリはこのフォルダに入っているので、インターネットに接続しなくても使えます。
この説明は、配布用パッケージのインストール・更新・アンインストールと、ファイルの場所です。
画面の使い方は、使い方の説明（USAGE-ja.txt）にあります。
英語の説明は README-en.txt にあります（English: see README-en.txt）。

■ インストール
1. インターネット（公開のリポジトリの Releases のページなど）からダウンロードした ZIP は、展開する前に「許可する」を
   付けます。付けずに展開すると、スマート アプリ コントロールがインストール（install.bat）を止めることがあります。
   (1) ダウンロードした ZIP を右クリックし、「プロパティ」を開きます。
   (2) 「全般」のタブの下のほうにある「許可する」にチェックを付けて、「OK」を押します。
   ・「許可する」の欄がないとき（ファイルサーバーや USB メモリからコピーした ZIP など）は、この手順は要りません。
2. ZIP を、すべて展開します。展開する場所は、ダウンロードのフォルダなど、どこでもかまいません。
   ・ZIP の中から直接は動きません。必ず展開してください。
3. 展開したフォルダ（sumikeshi-studio）の install.bat をダブルクリックします。インストールの種類を尋ねるので、
   1 か 2 を入力して Enter を押します（Enter だけなら 1）。前のインストールがあるときは、尋ねずに同じ種類で
   更新します（■ 新しいバージョンへの更新）。
   ・1（自分だけ）：管理者権限は要りません。%LOCALAPPDATA%\Programs\SumikeshiStudio にインストールします。
   ・2（この PC のすべてのユーザー）：管理者権限が要ります。C:\Program Files\SumikeshiStudio にインストールします。
     ネットワーク上のフォルダからはインストールできません。
   インストールが終わると、スタートメニューとデスクトップに「墨消しスタジオ」ができ、Windows の
   「インストールされているアプリ」に載ります。「Enter を押すと閉じます。」と出たら、Enter を押します。
   展開したフォルダは、インストールの後に削除してかまいません（インストールしたフォルダには、必要なものがすべて
   入っています）。
   install.bat の画面の文は、アプリの起動の画面で選んだ言語（選んでいなければ Windows の表示の言語）で出ます。
4. 各ユーザーが最初にアプリを起動したとき（■ 起動）、様式のフォルダに様式が1つもなければ、サンプルの国税庁の様式
   （扶養控除等申告書、保険料控除申告書、基・配・特・所の申告書）を入れるかを尋ねます。入れるときは「入れる」を
   押します。
0.2.0 までのバージョンを使っていたときは、インストールの後に、前に展開したフォルダを削除してかまいません
（install.bat の画面の最後に、そのフォルダの場所が出ます）。様式・作業ログ・設定は、そのまま使えます。

■ 起動
スタートメニューかデスクトップの「墨消しスタジオ」を選びます。
ショートカットがないときは、インストールしたフォルダ（自分だけ：%LOCALAPPDATA%\Programs\SumikeshiStudio、
すべてのユーザー：C:\Program Files\SumikeshiStudio）の start.bat をダブルクリックしても起動できます。
.bat のファイルには、ファイルをドラッグしないでください（名前に「&」を含むファイルで、その後ろが別のコマンドと
して動くおそれがあります）。ほかの起動のしかたは、USAGE-ja.txt の ■ 起動 にあります。

■ 様式のフォルダの既定の場所
起動の画面で様式のフォルダを選ばなければ、既定の場所（%LOCALAPPDATA%\SumikeshiStudio\forms）を使います。
既定の場所は、新しいバージョンに更新しても残ります。

■ コマンドラインの入口
コマンドラインから出力する入口は、インストールしたフォルダの sumikeshi-cli.bat です（使い方は、USAGE-ja.txt の
■ コマンドラインから出力する）。
例（自分だけのインストール）：%LOCALAPPDATA%\Programs\SumikeshiStudio\sumikeshi-cli.bat C:\scan --out C:\out
すべてのユーザー向けのインストールでは "C:\Program Files\SumikeshiStudio\sumikeshi-cli.bat" です（パスに空白があるので、
引用符で囲みます）。
・使い方の一覧は、sumikeshi-cli.bat --help で出ます。
・ほかのプログラムやスクリプトから呼ぶときは、ファイル名を1つずつ渡さずにフォルダを渡すか、インストールしたフォルダの
  python\python.exe を「-I -X utf8 -m sumikeshi_studio.cli」を付けて直接呼んでください。
  例：%LOCALAPPDATA%\Programs\SumikeshiStudio\python\python.exe -I -X utf8 -m sumikeshi_studio.cli C:\scan --out C:\out
  sumikeshi-cli.bat に渡した引数はコマンドプロンプト（cmd.exe）が読むので、「&」などを含むファイル名を引用符なしで
  渡すと、その後ろを別のコマンドとして実行するおそれがあります。sumikeshi-cli.bat にファイルをドラッグしたときも同じです。

■ 新しいバージョンへの更新
最新の配布用パッケージは、公開のリポジトリの Releases のページ（https://github.com/hohm-sdx/sumikeshi-studio/releases）に
あります。
1. アプリを閉じます。すべてのユーザー向けのインストールでは、この PC のほかのユーザーにも閉じてもらいます（サインインした
   まま起動しているユーザーがいると、更新は中止されます）。
2. 新しい ZIP をインターネットからダウンロードしたときは、展開する前に「許可する」を付けます（■ インストール の 1.）。
3. 新しい ZIP を展開し、そのフォルダの install.bat をダブルクリックします。インストールの種類は尋ねられず、
   前と同じ種類で更新されます（0.2.0 までのバージョンからの更新では、種類を尋ねます。■ インストール の 3.）。
   前のバージョンは新しいバージョンに置き換わります。様式・作業ログ・設定は残ります。
   インストールの種類を変えたいときは、先にアンインストールしてから（■ アンインストール）、インストールします。

■ アンインストール
1. アプリを閉じます。
2. Windows の「設定」の「アプリ」→「インストールされているアプリ」（Windows 10 では「アプリと機能」）で
   「墨消しスタジオ」（すべてのユーザー向けは「墨消しスタジオ（すべてのユーザー）」）を選び、「アンインストール」を
   押します。インストールしたフォルダの uninstall.bat をダブルクリックしても、アンインストールできます。
3. 出た画面で、アンインストールするときは Y を入力して Enter を押します。プログラム・ショートカット・「インストール
   されているアプリ」の登録を削除します。すべてのユーザー向けのアンインストールには、管理者権限が要ります。
4. このアカウントの作業ログ・設定・既定の場所の様式も削除するかを尋ねます。何も入力せずに Enter を押すと残します。
   起動の画面で選んだ、既定の場所でない様式のフォルダ（共有フォルダなど）は削除しません。ただし、そのフォルダが
   作業ログ・設定のフォルダ（%LOCALAPPDATA%\SumikeshiStudio・%APPDATA%\SumikeshiStudio）の中にあれば、一緒に削除します。
ほかのユーザーの作業ログ・設定・様式は削除しません。要らなければ、管理者が、各ユーザーの
C:\Users\（ユーザー名）\AppData\Local\SumikeshiStudio と C:\Users\（ユーザー名）\AppData\Roaming\SumikeshiStudio を削除してください。

■ Windows にアプリを止められたとき
install.bat などをダブルクリックしたときに、「スマート アプリ コントロールが安全でない可能性のあるファイルを
ブロックしました」と出て止まったときは、ZIP に「許可する」を付けずに展開した可能性があります。次のようにします。
1. 展開したフォルダを削除します。
2. ZIP に「許可する」を付けます（■ インストール の 1.）。
3. ZIP を展開し直し、install.bat をダブルクリックします。
アプリの部品は、アプリを起動したときに、読み込めるかを確かめます（インストールや更新の後、確認を一度通るまでは、
最長5分かかります）。部品の読み込みが止められたときのことは、USAGE-ja.txt の ■ Windows にアプリを止められたとき
にあります。

■ 作業ログと異常終了の記録の場所
・作業ログ：%LOCALAPPDATA%\SumikeshiStudio\worklog.csv
・異常終了の記録：%LOCALAPPDATA%\SumikeshiStudio\crash.log（同じフォルダに crash_previous.log があれば、それも）

■ このフォルダの中身
配布用パッケージ（ZIP を展開したフォルダ）：
install.bat        インストールと更新をする（app\app.zip を決まった場所に展開して、「インストールされているアプリ」と
                   ショートカットに登録する。■ インストール、■ 新しいバージョンへの更新）
scripts\           install.bat が呼ぶ PowerShell のスクリプト（install.ps1 と、共通の処理の common.ps1）と、PowerShell を
                   探す find_powershell.bat（どれも、直接は実行しません）
app\app.zip        アプリの本体（install.bat がインストール先に展開します。直接は開きません）
app\app.json       app.zip を確かめるための値（バージョン・大きさ・SHA-256 など）
インストールしたフォルダ（自分だけ：%LOCALAPPDATA%\Programs\SumikeshiStudio、すべてのユーザー：C:\Program Files\SumikeshiStudio）：
python\            Python 3.14 と、アプリ本体（Lib\site-packages\sumikeshi_studio）とライブラリ
uninstall.bat      アンインストールする（■ アンインストール）
start.bat          アプリを起動する
sumikeshi-cli.bat  画面を出さずに、コマンドラインから出力する（■ コマンドラインの入口）
scripts\           uninstall.bat が呼ぶ PowerShell のスクリプト（uninstall.ps1 と、共通の処理の common.ps1）と、PowerShell を
                   探す find_powershell.bat（どれも、直接は実行しません）
どちらにもあるもの：
README-ja.txt      この説明（日本語）
README-en.txt      この説明の英語版
USAGE-ja.txt       使い方の説明（日本語）
USAGE-en.txt       使い方の説明の英語版
version.txt        この配布用パッケージのバージョンと作った日、公開のソースの場所（Source）、
                   Python と PDFium のバージョンなどの記録
licenses\          ライセンスの全文と、部品ごとのライセンスの一覧（index.txt）
Python と各ライブラリのバージョン・ライセンス・全文の場所の一覧は、licenses\index.txt にあります。
Copyright (C) 2026 Hideki Ohmura
このアプリ（墨消しスタジオ）は、GNU Affero General Public License 3.0 のみ（AGPL-3.0-only）のもとで配っています。
AGPL 3.0 の第7条にもとづく追加の許可が付いています。全文と許可の文は licenses\sumikeshi-studio\ にあります。
このアプリは無保証です。法律が許す範囲で、作者はこのアプリについて何の保証もせず、このアプリを使ったことで生じた
損害について責任を負いません（AGPL 3.0 の第15条・第16条）。
この配布用パッケージに対応するアプリのソースは、公開のリポジトリ（https://github.com/hohm-sdx/sumikeshi-studio）の、
この配布用パッケージと同じバージョンのタグ（v とバージョン。version.txt の Source の行）にあります。
画面の部品として、Qt for Python（PySide6・shiboken6 6.12.0）を、GNU Lesser General Public License 3.0（LGPL 3.0）のもとで
使っています。LGPL 3.0 は GNU General Public License 3.0（GPL 3.0）に許可を足したもので、GPL 3.0 の全文も添えることを
求めています。LGPL 3.0 の全文は licenses\LGPL-3.0.txt に、GPL 3.0 の全文は licenses\GPL-3.0.txt にあります。
文字認識の部品が使うライブラリ shapely に入っている GEOS 3.14.1 は、GNU Lesser General Public License 2.1 の
もとで使っています（許諾文は licenses\ の shapely の項目にあります）。
Qt（PySide6・shiboken6 と Qt の qtbase）と GEOS のソースは、公開のリポジトリの Releases のページ
（https://github.com/hohm-sdx/sumikeshi-studio/releases）の、この配布用パッケージと同じバージョンの項目にあります。
この配布用パッケージには、Microsoft Visual C++ のランタイムの DLL が入っています。その条件は
licenses\Microsoft-Visual-C++-Runtime.txt にあります（英語の本文と日本語訳。英語の文を正とします）。この配布用パッケージを使う人は、
その条件に同意したものとします。
このソフトウェアは、一部が FreeType Team の成果に基づいています（PDF を画像にする部品 PDFium、画像を扱うライブラリ
Pillow、画面の部品 Qt のそれぞれに含まれる FreeType 2.14.3）。
Portions of this software are copyright © 1996-2026 The FreeType Project (www.freetype.org). All rights reserved.
