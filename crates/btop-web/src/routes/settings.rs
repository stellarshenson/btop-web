//! ACC-CONF-61-CONFIG-PAGES: the config menu's server rows and their write
//! path. With the read-only guard on, `readonly_guard` refuses the POST before
//! it reaches [`update`] and the rows render as text; with
//! `--allow-refresh-rate` the `update_ms` row stays a form and [`update`]
//! applies it in memory. With the guard off, a row is an htmx form whose POST
//! answers with the row re-rendered as HTML.
//!
//! ACC-CONF-148-OWN-FILE: a write goes to btop-web.conf only, never to the
//! btop.conf that `--config` loaded.

use std::collections::HashMap;

use askama::Template;
use axum::Form;
use axum::extract::State;
use axum::http::{HeaderMap, StatusCode, Uri, header};
use axum::response::{Html, IntoResponse, Response};

use crate::AppState;
use crate::config::{self, Config, ServerOption};
use crate::routes::READ_ONLY_REFUSAL;

/// One server option as the menu shows it.
pub struct CfgRow {
    pub option: &'static ServerOption,
    pub value: String,
    /// The answer to this row's last POST; empty on a page render.
    pub msg: String,
    /// Whether the row is a form; false renders the value as text.
    pub editable: bool,
    /// ACC-CONF-239-RATE-REMEMBERED: with `--readonly --allow-refresh-rate`
    /// the browser stores this row's rate and re-POSTs it on the next load.
    pub remember: bool,
}

impl CfgRow {
    pub fn new(
        option: &'static ServerOption,
        config: &Config,
        msg: String,
        editable: bool,
        remember: bool,
    ) -> Self {
        Self {
            option,
            value: config.get(option.key).unwrap_or_default(),
            msg,
            editable,
            remember,
        }
    }

    /// ACC-CONF-238-ALLOW-FLAG: in read-only mode only the `update_ms` row is
    /// a form, and only with `--allow-refresh-rate`; (`editable`, `remember`).
    pub fn flags(readonly: bool, allow_refresh_rate: bool, key: &str) -> (bool, bool) {
        let remember = readonly && allow_refresh_rate && key == "update_ms";
        (!readonly || remember, remember)
    }
}

#[derive(Template)]
#[template(path = "partials/cfg_key.html")]
struct CfgKey<'a> {
    row: &'a CfgRow,
}

/// `POST config`: validate one `key=value` pair with the file's parser, write
/// the key's line to btop-web.conf, then hand the new configuration to the
/// sampler. Nothing changes unless every step succeeds.
pub async fn update(
    State(state): State<AppState>,
    headers: HeaderMap,
    Form(form): Form<HashMap<String, String>>,
) -> Response {
    // ACC-NET-143-AGENT-MODES: a client applies no server option - the agents
    // own the configuration - so the boundary refuses the write instead of
    // editing the file the local agent reads at its next start.
    if state.client.is_some() {
        return (
            StatusCode::FORBIDDEN,
            "client mode: server options belong to the agents",
        )
            .into_response();
    }
    if !same_origin(&headers) {
        return (StatusCode::FORBIDDEN, "cross-origin request refused").into_response();
    }
    let key = form.get("key").map(String::as_str).unwrap_or_default();
    // ACC-CONF-238-ALLOW-FLAG: under the read-only guard the flag admitted
    // this POST, and only the update rate may pass. Every other key and every
    // other route stays refused.
    if state.readonly && (!state.allow_refresh_rate || key != "update_ms") {
        return (StatusCode::FORBIDDEN, READ_ONLY_REFUSAL).into_response();
    }
    let Some(option) = config::server_option(key) else {
        return (
            StatusCode::BAD_REQUEST,
            format!("not a server option: {key}"),
        )
            .into_response();
    };
    let (editable, remember) = CfgRow::flags(state.readonly, state.allow_refresh_rate, option.key);
    let file = state.config_file.lock().await;
    let current = state.config.borrow().clone();
    let refuse = |status, msg: String| {
        row(
            status,
            CfgRow::new(option, &current, msg, editable, remember),
        )
    };
    let Some(value) = form.get("value") else {
        return refuse(StatusCode::UNPROCESSABLE_ENTITY, "refused: no value".into());
    };
    let mut candidate = current.clone();
    let line = match candidate.set(key, value) {
        Ok(line) => line,
        Err(error) => {
            return refuse(
                StatusCode::UNPROCESSABLE_ENTITY,
                format!("refused: {error}"),
            );
        }
    };
    let msg = if state.readonly {
        // ACC-CONF-238-ALLOW-FLAG: the flag admits the rate in memory only;
        // btop-web.conf is never written under the read-only guard.
        "applied in memory until restart; this browser stores the rate and re-sends it on every page load"
            .to_string()
    } else {
        match file.clone() {
            Some(path) => {
                let saved = tokio::task::spawn_blocking(move || {
                    config::save(&path, option.key, &line).map_err(|error| (path, error))
                })
                .await
                .expect("the save task does not panic");
                match saved {
                    Ok(target) => format!("saved to {}", target.display()),
                    Err((path, error)) => {
                        return refuse(
                            StatusCode::INTERNAL_SERVER_ERROR,
                            format!(
                                "refused: could not write {}: {error}; nothing changed",
                                path.display()
                            ),
                        );
                    }
                }
            }
            None => "applied until restart; no btop-web.conf path: set HOME or XDG_CONFIG_HOME"
                .to_string(),
        }
    };
    state.config.send_replace(candidate.clone());
    row(
        StatusCode::OK,
        CfgRow::new(option, &candidate, msg, editable, remember),
    )
}

fn row(status: StatusCode, row: CfgRow) -> Response {
    match (CfgKey { row: &row }).render() {
        Ok(html) => (status, Html(html)).into_response(),
        Err(error) => {
            tracing::error!(%error, "failed to render a config row");
            StatusCode::INTERNAL_SERVER_ERROR.into_response()
        }
    }
}

/// The request's `Origin` names the host it was sent to. jupyter-server-proxy
/// keeps `Host`, so both read the proxy's address behind the lab.
fn same_origin(headers: &HeaderMap) -> bool {
    let text = |name| headers.get(name).and_then(|value| value.to_str().ok());
    let (Some(origin), Some(host)) = (text(header::ORIGIN), text(header::HOST)) else {
        return false;
    };
    origin
        .parse::<Uri>()
        .ok()
        .and_then(|uri| {
            uri.authority()
                .map(|authority| authority.as_str().eq_ignore_ascii_case(host))
        })
        .unwrap_or(false)
}
