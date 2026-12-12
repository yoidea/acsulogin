# acsulogin

信州大学の学内ネットワークのACSUにSSOログインするためのシェルスクリプト

ACSUとは: https://www.shinshu-u.ac.jp/institution/iic/service/portalsiteacsu.html

macOS向け。macOS標準の Bash、`security`、`base64`、`curl` を使用します。

## インストール

Homebrewからインストールできる
```bash
brew tap yoidea/acsulogin
brew install acsulogin
```

もしくは手動でインストール
```bash
git clone https://github.com/yoidea/acsulogin.git
cd acsulogin/
mkdir -p "$HOME/.local/bin"
install -m 755 acsu "$HOME/.local/bin/acsu"
```

手動の場合は `$HOME/.local/bin` を `PATH` に追加してください。

## 使用法
- `acsu`: ACSUネットワークにログイン（省略形）
- `acsu init`: IDとパスワードをKeychainに保存・更新する
- `acsu login`: ACSUネットワークにログイン
- `acsu reset`: 確認後、Keychainの認証情報を削除する
- `acsu --help`: ヘルプを表示する

## 認証情報の保存

`acsu init` で入力したIDとパスワードは、macOSのデフォルトKeychainに保存します。
サービス名は `com.github.yoidea.acsulogin`、アカウント名は `default`、ラベルは `ACSU` です。
1ユーザーにつき1組の認証情報を管理し、再度 `acsu init` を実行すると更新します。
Keychainがロックされている場合やアクセス許可を求められた場合は、macOSの案内に従ってください。

認証情報は文字列を正確に保持するため、`v1:<Base64のID>:<Base64のパスワード>` 形式で
Keychainのパスワード欄に格納します。Base64は表現形式で、保護はKeychainが行います。
入力は各1行で、先頭・末尾の空白、バックスラッシュ、記号、非ASCII文字を保持します。
Keychainへの保存時もHTTP送信時も、パスワードを外部コマンドの引数や一時ファイルに渡しません。

インストール先や実行ディレクトリに設定ファイルを作成しないため、Homebrewの更新や
シンボリックリンク経由の実行でも同じKeychain項目を使用します。

## 旧版からの移行

更新後に `acsu init` を実行し、IDとパスワードを再入力してください。
旧版の `acsu.conf` と `.acsupw` は読み込みません。
新しい設定での動作確認後、旧版のインストール先にある両ファイルを手動で削除してください。
旧ファイルには復号に必要な鍵も含まれるため、残さないようにしてください。
`acsu reset` が削除するのはKeychainの項目だけです。

この変更は認証情報の保存と送信方法を対象にしています。接続先URLと認証フローは従来のままで、
現在の大学システムへの対応は別途確認が必要です。

## 開発時の検証

macOS上で次を実行します（Python 3はテストにのみ必要です）。

```bash
bash -n acsu
python3 -m unittest discover -s tests -v
```

テストはKeychainを代替コマンドに置き換え、通信をローカルHTTPサーバーに限定します。
実際のKeychainや大学の認証サーバーにはアクセスしません。
