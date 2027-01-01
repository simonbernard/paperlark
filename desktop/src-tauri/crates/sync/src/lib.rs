//! The desktop app's link to the Paperlark server (ARCHITECTURE.md, section 6.7).

pub mod api;
pub mod deletes;
pub mod first_sync;
pub mod ignore;
pub mod local;
pub mod names;
mod place;
pub mod pull;
pub mod push;
pub mod server;
pub mod setup;
pub mod state;

pub use api::{Client, Error, Login, User, is_document_id};
pub use server::{ServerUrlError, server_url};

/// Bytes as lowercase hexadecimal, as the server writes SHA-256 sums.
pub fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}
