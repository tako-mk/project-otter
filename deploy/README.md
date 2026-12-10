# 学校のpublic_htmlで公開する

## 今回使う構成

```text
スマホ / PC
  ↓ HTTPS
https://student.hamako-ths.ed.jp/~ei2421/supportter/
  ├─ index.html・assets・PWA
  └─ api.php（中継のみ）
       ↓ HTTP、固定の127.0.0.1:18421
     FastAPI（学校サーバー内でnohup起動）
       ├─ Supabase DB / Private Storage
       └─ Ollama
```

ブラウザーからの通信は既存のHTTPSを使い、同じサーバー内のPHP→FastAPIはHTTPにします。API用の公開ポートやApacheのリバースプロキシ設定を追加する構成ではありません。PHPのcURL拡張と、PHPプロセスから127.0.0.1への通信が許可されていることが必要です。SSH先とPHPの実行ホストが別の場合、この127.0.0.1方式は使えません。

2026-12-04に学校サーバーでのAPI起動確認後、public_html/supportterへ24ファイルを配置しました。実公開URLでログイン画面・未認証APIの401・存在しないテスト用アカウントのログイン拒否400（現行APIの仕様）・HTTPS・PWAマニフェスト・Service Workerの有効化を確認済みです。実アカウントでのログイン後の操作は本人のアカウントで確認してください。ローカルの実PHP・FastAPI・Edgeでは、学校と同じ/~ei2421/supportter/の配置で、ログイン・認証・JSON更新・日本語検索・複数添付・バイナリ画像・PWAのオフライン案内を検証しています。

## 1. SSHで学校サーバーへ接続して確認

```sh
python3 --version
php -r 'echo "PHP ", PHP_VERSION, " / cURL ", function_exists("curl_init") ? "OK" : "NG", PHP_EOL;'
```

Pythonは3.10以上が必要です。CLIとWebのPHP設定が違う場合があるので、最終的には公開したapi.phpでも確認します。共用サーバーのため、使用するポート18421が利用可能か確認してください。別のポートを使う場合は、起動側とビルド側の番号をそろえます。

## 2. Pythonはpublic_htmlの外で準備

プロジェクトが `~/project-otter` に見える前提の例です。環境の実パスに合わせてください。Windows用venvはLinuxでは使えないため、SSH側で新しく作ります。

```sh
cd ~/project-otter
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

既存のDB・Storage・SMTP・Ollama設定がある.envに、公開用として以下を設定します。.envはpublic_htmlの外に置いてください。

```dotenv
APP_ENV=production
JWT_SECRET_KEY=十分な長さのランダム文字列
APP_BASE_URL=https://student.hamako-ths.ed.jp
APP_UI_URL=https://student.hamako-ths.ed.jp/~ei2421/supportter/
CORS_ALLOWED_ORIGINS=
AI_WORKER_ENABLED=false
```

JWT_SECRET_KEYは `.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(48))"` で生成した値を設定します。値を他人に送ったり、公開用JSへ書いたりしません。本番は32文字以上を必須にしています。開発環境で未設定なら起動ごとの一時キーになり、再起動後に再ログインが必要です。

AIは接続を確認できた後に有効化してください。PHPと画面が同じオリジンなので、今回の中継方式ではCORS追加は不要です。APP_UI_URLは招待の表示先と一致させ、メール確認リンクにもこのURLを使います。

## 3. nohupでAPIを起動

```sh
SUPPORTTER_PORT=18421 bash deploy/start-nohup.sh
curl http://127.0.0.1:18421/
```

`{"message":"project otter api"}` が返ることを確認します。APIは127.0.0.1だけで待ち受けます。起動スクリプトは `.run/api.pid` と `.run/api.log` を非公開側へ保存し、記録済みのプロセスが存在すると重複起動を止めます。停止時はPIDを確認して対象のプロセスだけを終了してください。nohupはSSH切断後も動かす方法であり、サーバー再起動時の自動復旧ではありません。

## 4. 公開用ファイルを作成

Windows上の現在のプロジェクト、またはLinux上のプロジェクトで実行できます。

```sh
python scripts/build_public_site.py --php-proxy --backend-port 18421 --output dist/php-public/supportter
```

出力:

- `dist/php-public/supportter/`: public_htmlへ置くファイル一式
- `dist/php-public/supportter.zip`: 同じ内容のZIP

このsupportterフォルダーだけを `public_html/supportter/` へコピーします。既存のpublic_html/index.htmlを上書きしません。プロジェクト全体・.env・app・tests・仮想環境・Gitデータは公開フォルダーに置きません。公開用api.phpの転送先はビルド時の固定値で、リクエストから任意のホストを指定できません。

## 5. 公開先で確認

```text
https://student.hamako-ths.ed.jp/~ei2421/supportter/
https://student.hamako-ths.ed.jp/~ei2421/supportter/api.php?path=%2Fauth%2Fme
```

2つ目は未ログインなら **401のJSON** が返ればPHP→FastAPIまで届いています。502ならAPI未起動、ポート違い、PHPからの内部通信制限などを確認します。503でcURLが必要と出る場合はPHPの拡張が有効か確認します。APIが動くSSHホストとPHP実行ホストが同じかも確認してください。

ログイン・投稿・画像添付表示・課題提出・招待・メール確認を試し、iPhone/Androidでホーム画面追加を確認します。PWAの範囲はsupportterフォルダー内で、オフライン時は公開の案内HTMLだけを返します。API応答・認証情報・学習記録はService Workerへ保存しません。

## 添付の扱い

PHPがmultipartを自動解析すると、同名の複数ファイルやバイナリが変わる場合があります。そのためブラウザーからPHPへは元の本文をoctet-streamとして送り、PHPからFastAPIへ元のContent-Typeと本文をそのまま中継します。10MiBの複数添付でも検証済みです。PHP側の本文受信は65MiBまでで、FastAPI側の10ファイル・各6MiBの制限も維持します。

学校のPHP設定やWebサーバーのリクエスト上限によって大きい添付が拒否される場合があります。エラー時はファイルを分けてください。PHPの警告がJSONへ混ざる場合は、そのディレクトリのPHP設定でdisplay_errorsを無効にできるか確認します。既存の.htaccessや学校全体の設定はこの準備では変更しません。

## 認証付きアプリとしての公開先

学校の/~ユーザー名/が共通ホストの場合、ほかのユーザーのページもブラウザー上は同じオリジンです。生徒に本格提供する段階では、専用サブドメイン等でオリジンを分けられるかを確認してください。今回の中継方式はその分離を行うものではありません。

## 別構成を使う場合

PHPを使わず、管理者のHTTPSプロキシや別サーバーのAPIを使う構成にも対応しています。

```sh
python scripts/build_public_site.py --api-base-url https://api.example.edu --output dist/direct-public/supportter
```

別オリジンのAPIではサーバーの `CORS_ALLOWED_ORIGINS=https://student.hamako-ths.ed.jp` を設定します。PHP中継と--api-base-urlは同時に指定しません。引数なしのビルドはAPI未設定でログインを無効にした画面確認用です。

参考: [PHPの生リクエスト本文](https://www.php.net/manual/en/wrappers.php.php)、[PHP cURL](https://www.php.net/curl)、[FastAPI CORS](https://fastapi.tiangolo.com/tutorial/cors/)。


## 設定変更後の再起動

同じユーザー・同じプロジェクト・同じポートのUvicornであることをPID・作業ディレクトリ・起動引数で確認してから停止し、再起動できます。新しい設定の読み込み確認に失敗した場合や、別のプロセスだった場合は停止しません。

```sh
cd ~/project-otter
SUPPORTTER_PORT=18421 bash deploy/start-nohup.sh --restart
curl http://127.0.0.1:18421/
```

AI_WORKER_ENABLEDなどの設定は実行中プロセスへ自動反映されません。再起動後、生徒でAIフィードバックを開いて作成してください。Ollamaは学校サーバーからも接続可能である必要があります。


## グループチャネル追加時のDB変更

`migrations/017_group_channels.sql` はこの環境のSupabaseへ適用済みです。APIを再起動すると反映されます。別環境ではSQLをDBへ適用してからAPIを再起動します。参加情報用のchannel_membersテーブルだけを追加し、既存のチャネルやメンバーは変更しません。新テーブルはRLSを有効化し、anon/authenticatedからの直接アクセスを禁止します。
