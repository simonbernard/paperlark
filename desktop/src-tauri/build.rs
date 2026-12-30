fn main() {
    // The app icon is embedded at compile time; without this a changed icon is not picked up.
    println!("cargo:rerun-if-changed=icons");
    tauri_build::build();
}
