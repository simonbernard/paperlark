//! Reading the server address the user typed.

use std::net::IpAddr;

use url::{Host, Url};

#[derive(Debug, thiserror::Error, PartialEq, Eq)]
pub enum ServerUrlError {
    #[error("not a server address")]
    Invalid,
    /// Credentials must not cross the network unencrypted (README, section Tenants).
    #[error("only this computer may be reached without HTTPS")]
    Insecure,
}

/// The base URL of a Paperlark server, ending in `/`, from what the user typed.
///
/// Without a scheme HTTPS is assumed, except for this computer, whose development stack
/// serves plain HTTP at `http://localhost:8080`. Plain HTTP is accepted only for this computer.
pub fn server_url(input: &str) -> Result<Url, ServerUrlError> {
    let input = input.trim();
    let has_scheme = input.contains("://");
    let with_scheme = if has_scheme {
        input.to_owned()
    } else {
        format!("https://{input}")
    };
    let mut url = Url::parse(&with_scheme).map_err(|_| ServerUrlError::Invalid)?;
    let host = url.host().ok_or(ServerUrlError::Invalid)?;
    let local = is_loopback(&host);
    if !has_scheme && local {
        url.set_scheme("http")
            .map_err(|_| ServerUrlError::Invalid)?;
    }
    match url.scheme() {
        "https" => {}
        "http" if local => {}
        "http" => return Err(ServerUrlError::Insecure),
        _ => return Err(ServerUrlError::Invalid),
    }
    if !url.username().is_empty() || url.password().is_some() {
        return Err(ServerUrlError::Invalid);
    }
    url.set_query(None);
    url.set_fragment(None);
    if !url.path().ends_with('/') {
        let path = format!("{}/", url.path());
        url.set_path(&path);
    }
    Ok(url)
}

fn is_loopback(host: &Host<&str>) -> bool {
    match host {
        Host::Domain(name) => *name == "localhost" || name.ends_with(".localhost"),
        Host::Ipv4(ip) => IpAddr::V4(*ip).is_loopback(),
        Host::Ipv6(ip) => IpAddr::V6(*ip).is_loopback(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ok(input: &str) -> String {
        server_url(input).unwrap().to_string()
    }

    #[test]
    fn a_bare_host_means_https() {
        assert_eq!(
            ok(" paperlark.example.com "),
            "https://paperlark.example.com/"
        );
    }

    #[test]
    fn a_bare_local_address_means_http_unless_https_is_typed() {
        assert_eq!(ok("localhost:8080"), "http://localhost:8080/");
        assert_eq!(ok("127.0.0.1:8080"), "http://127.0.0.1:8080/");
        assert_eq!(ok("https://localhost:8443"), "https://localhost:8443/");
    }

    #[test]
    fn keeps_port_and_path_and_ends_in_a_slash() {
        assert_eq!(
            ok("https://home.example:8443/paperlark?x=1#top"),
            "https://home.example:8443/paperlark/"
        );
    }

    #[test]
    fn plain_http_only_for_this_computer() {
        assert_eq!(ok("http://localhost:8080"), "http://localhost:8080/");
        assert_eq!(ok("http://127.0.0.1:8080"), "http://127.0.0.1:8080/");
        assert_eq!(ok("http://[::1]:8080"), "http://[::1]:8080/");
        assert_eq!(
            server_url("http://192.168.1.20:8080"),
            Err(ServerUrlError::Insecure)
        );
        assert_eq!(
            server_url("http://paperlark.example.com"),
            Err(ServerUrlError::Insecure)
        );
    }

    #[test]
    fn rejects_what_is_not_a_web_server_address() {
        for input in [
            "",
            "ftp://example.com",
            "https://",
            "https://user:pw@example.com",
        ] {
            assert_eq!(server_url(input), Err(ServerUrlError::Invalid), "{input}");
        }
    }
}
