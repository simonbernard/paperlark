//! The API client against a fake server that answers like the Paperlark API.

use paperlark_sync::{Client, Error, server_url};
use serde_json::json;
use wiremock::matchers::{body_json, header, method, path};
use wiremock::{Mock, MockServer, ResponseTemplate};

async fn client(server: &MockServer) -> Client {
    Client::new(server_url(&server.uri()).unwrap())
}

#[tokio::test]
async fn login_asks_for_a_device_session_and_returns_its_token() {
    let server = MockServer::start().await;
    Mock::given(method("POST"))
        .and(path("/api/auth/login"))
        .and(header("X-Paperlark-Request", "1"))
        .and(body_json(json!({
            "email": "alice@example.com", "password": "secret", "kind": "device", "label": "Laptop",
        })))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({
            "email": "alice@example.com", "tenant_id": "t1", "token": "tok",
        })))
        .expect(1)
        .mount(&server)
        .await;

    let login = client(&server)
        .await
        .login("alice@example.com", "secret", "Laptop")
        .await
        .unwrap();

    assert_eq!(
        (login.email.as_str(), login.token.as_str()),
        ("alice@example.com", "tok")
    );
}

#[tokio::test]
async fn requests_carry_the_token_and_the_server_base_path() {
    let server = MockServer::start().await;
    Mock::given(method("GET"))
        .and(path("/paperlark/api/auth/me"))
        .and(header("Authorization", "Bearer tok"))
        .respond_with(
            ResponseTemplate::new(200)
                .set_body_json(json!({ "email": "alice@example.com", "tenant_id": "t1" })),
        )
        .mount(&server)
        .await;
    let base = server_url(&format!("{}/paperlark", server.uri())).unwrap();

    let user = Client::new(base).with_token("tok").me().await.unwrap();

    assert_eq!(user.email, "alice@example.com");
}

#[tokio::test]
async fn api_errors_keep_their_code_and_a_revoked_session_is_unauthorized() {
    let server = MockServer::start().await;
    Mock::given(path("/api/auth/me"))
        .respond_with(ResponseTemplate::new(401).set_body_json(json!({
            "detail": "Authentication required", "code": "authentication_required", "params": {},
        })))
        .mount(&server)
        .await;

    let error = client(&server)
        .await
        .with_token("old")
        .me()
        .await
        .unwrap_err();

    assert_eq!(error.code(), "authentication_required");
    assert!(error.is_unauthorized());
}

#[tokio::test]
async fn another_web_server_is_not_paperlark_and_a_bad_gateway_is_unreachable() {
    let server = MockServer::start().await;
    Mock::given(path("/api/auth/me"))
        .respond_with(ResponseTemplate::new(404).set_body_string("<html>Not found</html>"))
        .mount(&server)
        .await;
    Mock::given(path("/api/settings"))
        .respond_with(ResponseTemplate::new(502))
        .mount(&server)
        .await;
    let client = client(&server).await;

    assert!(matches!(client.me().await, Err(Error::NotPaperlark(_))));
    assert_eq!(client.language().await.unwrap_err().code(), "network");
}

#[tokio::test]
async fn a_closed_port_is_unreachable() {
    let port = std::net::TcpListener::bind("127.0.0.1:0")
        .unwrap()
        .local_addr()
        .unwrap()
        .port();
    let base = server_url(&format!("http://127.0.0.1:{port}")).unwrap();

    let error = Client::new(base).me().await.unwrap_err();

    assert_eq!(error.code(), "network");
}

#[tokio::test]
async fn sign_out_revokes_only_the_current_session() {
    let server = MockServer::start().await;
    Mock::given(method("GET"))
        .and(path("/api/auth/sessions"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!([
            { "id": "browser", "current": false },
            { "id": "this-device", "current": true },
        ])))
        .mount(&server)
        .await;
    Mock::given(method("DELETE"))
        .and(path("/api/auth/sessions/this-device"))
        .and(header("X-Paperlark-Request", "1"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({ "ok": true })))
        .expect(1)
        .mount(&server)
        .await;

    client(&server)
        .await
        .with_token("tok")
        .sign_out()
        .await
        .unwrap();
}

#[tokio::test]
async fn language_comes_from_the_library_settings() {
    let server = MockServer::start().await;
    Mock::given(path("/api/settings"))
        .respond_with(ResponseTemplate::new(200).set_body_json(json!({
            "settings": { "name": "Home", "language": "de" },
        })))
        .mount(&server)
        .await;

    assert_eq!(client(&server).await.language().await.unwrap(), "de");
}

#[tokio::test]
async fn search_passes_the_body_and_answer_through() {
    let server = MockServer::start().await;
    let body = json!({ "q": "rechnung", "library": "documents", "mode": "rules", "limit": 20 });
    Mock::given(method("POST"))
        .and(path("/api/search"))
        .and(header("Authorization", "Bearer tok"))
        .and(body_json(body.clone()))
        .respond_with(
            ResponseTemplate::new(200).set_body_json(json!({ "results": [], "total": 0 })),
        )
        .expect(1)
        .mount(&server)
        .await;

    let answer = client(&server)
        .await
        .with_token("tok")
        .search(&body)
        .await
        .unwrap();

    assert_eq!(answer["total"], 0);
}

#[tokio::test]
async fn preview_returns_the_bytes_and_type_and_takes_only_ids() {
    let server = MockServer::start().await;
    let id = "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21";
    Mock::given(path(format!("/api/documents/{id}/preview")))
        .respond_with(ResponseTemplate::new(200).set_body_raw(vec![0xff, 0xd8], "image/jpeg"))
        .expect(1)
        .mount(&server)
        .await;
    let client = client(&server).await.with_token("tok");

    assert_eq!(
        client.preview(id).await.unwrap(),
        (vec![0xff, 0xd8], "image/jpeg".to_owned())
    );
    let error = client.preview("../../api/auth/sessions").await.unwrap_err();
    assert_eq!(error.code(), "document_not_found");
}

#[tokio::test]
async fn document_details_take_only_ids() {
    let server = MockServer::start().await;
    let id = "0b9d2c1e-5f4a-4c3b-9a8e-7d6c5b4a3f21";
    Mock::given(path(format!("/api/documents/{id}")))
        .respond_with(
            ResponseTemplate::new(200).set_body_json(json!({ "id": id, "tags": ["cat"] })),
        )
        .mount(&server)
        .await;
    let client = client(&server).await.with_token("tok");

    assert_eq!(client.document(id).await.unwrap()["tags"][0], "cat");
    assert_eq!(
        client.document("../settings").await.unwrap_err().code(),
        "document_not_found"
    );
}
