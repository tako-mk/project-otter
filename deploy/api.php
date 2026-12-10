<?php
// Public gateway only. Database, Storage, JWT and Ollama secrets stay outside public_html.
// The destination is fixed at build time, never supplied by an HTTP request.
declare(strict_types=1);
const SUPPORTTER_BACKEND_PORT = 18421;
const SUPPORTTER_MAX_BODY = 65 * 1024 * 1024;
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');

function fail_request(int $status, string $message): void {
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['detail' => $message], JSON_UNESCAPED_UNICODE);
    exit;
}

$method = $_SERVER['REQUEST_METHOD'] ?? '';
if (!in_array($method, ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], true)) {
    header('Allow: GET, POST, PUT, PATCH, DELETE');
    fail_request(405, 'このメソッドは利用できません。');
}
$path = $_GET['path'] ?? '';
if (!is_string($path) || strlen($path) > 8192 || preg_match('/[\x00-\x20\x7f\\\\]/', $path)) {
    fail_request(400, 'APIのパスが不正です。');
}
$parts = parse_url($path);
if ($parts === false || isset($parts['scheme']) || isset($parts['host']) || isset($parts['fragment'])
    || !preg_match('~^/(auth|groups|group-invitations|subjects|channels|posts|assignments|submissions|files|notifications|me)(/|$)~D', $parts['path'] ?? '')) {
    fail_request(400, 'APIのパスが不正です。');
}
$decoded = rawurldecode($parts['path']);
if (preg_match('~(^|/)\.\.?(/|$)|[\x00-\x20\x7f\\\\]~', $decoded)) {
    fail_request(400, 'APIのパスが不正です。');
}
if (!function_exists('curl_init')) {
    fail_request(503, 'PHPのcURL拡張が必要です。サーバーのPHP設定を確認してください。');
}
$length = $_SERVER['CONTENT_LENGTH'] ?? '0';
if (!ctype_digit((string)$length) || (int)$length > SUPPORTTER_MAX_BODY) {
    fail_request(413, '送信データが大きすぎます。ファイルを分けて送信してください。');
}
$input = fopen('php://input', 'rb');
$body = fopen('php://temp/maxmemory:2097152', 'w+b');
if ($input === false || $body === false) {
    fail_request(503, '送信データの一時保存に失敗しました。');
}
$size = stream_copy_to_stream($input, $body, SUPPORTTER_MAX_BODY + 1);
fclose($input);
if ($size === false || $size > SUPPORTTER_MAX_BODY) {
    fclose($body);
    fail_request(413, '送信データが大きすぎます。');
}
if ($size !== (int)$length) {
    fclose($body);
    fail_request(413, 'PHPの受信上限によりデータを受け取れませんでした。post_max_sizeなどの設定を確認してください。');
}
rewind($body);
$headers = ['Accept: application/json', 'Expect:'];
$authorization = $_SERVER['HTTP_X_SUPPORTTER_AUTHORIZATION'] ?? $_SERVER['HTTP_AUTHORIZATION'] ?? $_SERVER['REDIRECT_HTTP_AUTHORIZATION'] ?? '';
if ($authorization !== '') {
    if (!is_string($authorization) || !preg_match('/\ABearer [A-Za-z0-9._~+-]+\z/', $authorization)) {
        fclose($body);
        fail_request(400, '認証ヘッダーが不正です。');
    }
    $headers[] = 'Authorization: ' . $authorization;
}
// The browser wraps multipart as octet-stream so PHP cannot consume/reshape file fields.
$contentType = $_SERVER['HTTP_X_SUPPORTTER_CONTENT_TYPE'] ?? $_SERVER['CONTENT_TYPE'] ?? 'application/octet-stream';
if (!is_string($contentType) || strlen($contentType) > 512 || preg_match('/[\r\n\x00]/', $contentType)) {
    fclose($body);
    fail_request(400, '送信形式が不正です。');
}
if ($method !== 'GET') {
    $headers[] = 'Content-Type: ' . $contentType;
    $headers[] = 'Content-Length: ' . $size;
}
$responseHeaders = [];
$curl = curl_init('http://127.0.0.1:' . SUPPORTTER_BACKEND_PORT . $path);
curl_setopt_array($curl, [
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_FOLLOWLOCATION => false,
    CURLOPT_PROXY => '',
    CURLOPT_CONNECTTIMEOUT => 3,
    CURLOPT_TIMEOUT => 90,
    CURLOPT_HTTPHEADER => $headers,
    CURLOPT_HEADERFUNCTION => function ($handle, string $line) use (&$responseHeaders): int {
        if (stripos($line, 'HTTP/') === 0) { $responseHeaders = []; }
        $colon = strpos($line, ':');
        if ($colon !== false) {
            $name = strtolower(trim(substr($line, 0, $colon)));
            if (in_array($name, ['content-type', 'content-disposition', 'retry-after'], true)) {
                $responseHeaders[$name] = trim(substr($line, $colon + 1));
            }
        }
        return strlen($line);
    },
]);
if ($method !== 'GET') {
    curl_setopt($curl, CURLOPT_UPLOAD, true);
    curl_setopt($curl, CURLOPT_INFILE, $body);
    curl_setopt($curl, CURLOPT_INFILESIZE, $size);
}
curl_setopt($curl, CURLOPT_CUSTOMREQUEST, $method);
$response = curl_exec($curl);
$status = (int)curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
curl_close($curl);
fclose($body);
if ($response === false || $status < 200 || $status > 599 || ($status >= 300 && $status < 400)) {
    fail_request(502, 'バックエンドへ接続できません。FastAPIの起動状態とPHPからの内部通信を確認してください。');
}
http_response_code($status);
foreach ($responseHeaders as $name => $value) {
    if (!preg_match('/[\r\n\x00]/', $value)) { header($name . ': ' . $value); }
}
if (!isset($responseHeaders['content-type'])) { header('Content-Type: application/json; charset=utf-8'); }
echo $response;
