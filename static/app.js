(function () {
  "use strict";

  const state = {
    currentLang: "es",
    editorMode: "guided",
    cvData: null,
    statusData: null,
    logsLines: []
  };

  function clearEl(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function el(tag, opts, children) {
    const node = document.createElement(tag);
    if (opts) {
      if (opts.className) {
        node.className = opts.className;
      }
      if (opts.text !== undefined && opts.text !== null) {
        node.textContent = String(opts.text);
      }
      if (opts.attrs) {
        Object.keys(opts.attrs).forEach(function (k) {
          const val = opts.attrs[k];
          if (val !== undefined && val !== null) {
            node.setAttribute(k, String(val));
          }
        });
      }
      if (opts.on) {
        Object.keys(opts.on).forEach(function (evt) {
          node.addEventListener(evt, opts.on[evt]);
        });
      }
    }
    if (Array.isArray(children)) {
      children.forEach(function (child) {
        if (child !== null && child !== undefined) {
          if (typeof child === "string") {
            node.appendChild(document.createTextNode(child));
          } else {
            node.appendChild(child);
          }
        }
      });
    }
    return node;
  }

  function safeExternalUrl(raw) {
    if (!raw || typeof raw !== "string") {
      return null;
    }
    const trimmed = raw.trim();
    if (!trimmed) {
      return null;
    }
    let candidate = trimmed;
    if (!/^https?:\/\//i.test(candidate)) {
      if (/^[a-z0-9.-]+\.[a-z]{2,}/i.test(candidate)) {
        candidate = "https://" + candidate;
      } else {
        return null;
      }
    }
    try {
      const parsed = new URL(candidate);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        return parsed.href;
      }
    } catch (_err) {
      return null;
    }
    return null;
  }

  function showToast(message, kind) {
    const area = document.getElementById("toast-area");
    if (!area) {
      return;
    }
    const cssClass = kind === "err" ? "toast toast-err" : kind === "ok" ? "toast toast-ok" : "toast toast-info";
    const toast = el("div", { className: cssClass, text: message });
    area.appendChild(toast);
    window.setTimeout(function () {
      if (toast.parentNode === area) {
        area.removeChild(toast);
      }
    }, 5500);
  }

  async function apiFetch(url, options) {
    const fetchOpts = Object.assign({ headers: {} }, options || {});
    if (fetchOpts.body && typeof fetchOpts.body !== "string") {
      fetchOpts.headers["Content-Type"] = "application/json";
      fetchOpts.body = JSON.stringify(fetchOpts.body);
    }
    const resp = await fetch(url, fetchOpts);
    let data = null;
    const contentType = resp.headers.get("content-type") || "";
    if (contentType.indexOf("application/json") !== -1) {
      data = await resp.json();
    } else {
      data = { message: await resp.text() };
    }
    if (!resp.ok) {
      const detail = (data && (data.detail || data.message || data.error)) || ("Error HTTP " + resp.status);
      const errMsg = typeof detail === "string" ? detail : JSON.stringify(detail);
      throw new Error(errMsg);
    }
    return data;
  }

  function statusBadge(status) {
    const s = (status || "pending").toLowerCase();
    let cls = "badge badge-neutral";
    if (s === "synchronized" || s === "success" || s === "ok" || s === "completed") {
      cls = "badge badge-ok";
    } else if (s === "pending" || s === "dry_run" || s === "captcha_required") {
      cls = "badge badge-warn";
    } else if (s === "error" || s === "failed") {
      cls = "badge badge-err";
    }
    return el("span", { className: cls, text: status || "pending" });
  }

  function switchTab(tabId) {
    document.querySelectorAll(".tab-btn").forEach(function (btn) {
      btn.classList.toggle("active", btn.getAttribute("data-tab") === tabId);
    });
    document.querySelectorAll(".tab-panel").forEach(function (panel) {
      panel.classList.toggle("active", panel.id === "tab-" + tabId);
    });
  }

  async function loadHealth() {
    const pill = document.getElementById("health-pill");
    try {
      const data = await apiFetch("/api/health");
      pill.className = "pill pill-ok";
      pill.textContent = "Servidor Activo (" + (data.craft || "ok") + ")";
    } catch (_err) {
      pill.className = "pill pill-err";
      pill.textContent = "Servidor Desconectado";
    }
  }

  function renderStatus(data) {
    state.statusData = data;
    const syncBox = document.getElementById("sync-status-box");
    clearEl(syncBox);

    const hashes = data.cv_hashes || {};
    const portals = data.portals || {};
    const list = el("div", { className: "kv-list" }, [
      el("div", { className: "kv-row" }, [
        el("span", { className: "kv-key", text: "Última sincronización global" }),
        el("span", { className: "kv-val", text: data.last_sync_date || "Sin registros" })
      ]),
      el("div", { className: "kv-row" }, [
        el("span", { className: "kv-key", text: "Hash CV Español (SHA-256)" }),
        el("span", { className: "kv-val", text: hashes.es ? hashes.es.slice(0, 16) + "..." : "No calculado" })
      ]),
      el("div", { className: "kv-row" }, [
        el("span", { className: "kv-key", text: "Hash CV Inglés (SHA-256)" }),
        el("span", { className: "kv-val", text: hashes.en ? hashes.en.slice(0, 16) + "..." : "No calculado" })
      ])
    ]);

    Object.keys(portals).forEach(function (pName) {
      const pInfo = portals[pName] || {};
      list.appendChild(
        el("div", { className: "kv-row" }, [
          el("span", { className: "kv-key", text: "Portal " + pName.toUpperCase() }),
          statusBadge(pInfo.status)
        ])
      );
    });
    syncBox.appendChild(list);

    // Render portal cards
    ["linkedin", "indeed"].forEach(function (portalName) {
      const box = document.getElementById("portal-" + portalName + "-status");
      if (!box) {
        return;
      }
      clearEl(box);
      const info = portals[portalName] || {};
      box.appendChild(
        el("div", { className: "kv-list" }, [
          el("div", { className: "kv-row" }, [
            el("span", { className: "kv-key", text: "Estado actual" }),
            statusBadge(info.status || "pending")
          ]),
          el("div", { className: "kv-row" }, [
            el("span", { className: "kv-key", text: "Última sincronización" }),
            el("span", { className: "kv-val", text: info.last_sync_date || "Nunca" })
          ]),
          el("div", { className: "kv-row" }, [
            el("span", { className: "kv-key", text: "Última sección" }),
            el("span", { className: "kv-val", text: info.last_successful_section || "N/A" })
          ]),
          info.error_log
            ? el("div", { className: "kv-row" }, [
                el("span", { className: "kv-key", text: "Último error" }),
                el("span", { className: "kv-val", text: info.error_log })
              ])
            : null
        ])
      );
    });

    // Render docs availability
    renderDocsFiles(data.docs || {});

    // Render Telegram & API config booleans (never expose values)
    const tgBox = document.getElementById("telegram-status-box");
    if (tgBox) {
      clearEl(tgBox);
      const integrations = data.integrations || {};
      const rows = [
        {
          label: "TELEGRAM_BOT_TOKEN configurado",
          ok: Boolean(integrations.telegram_bot_token_configured)
        },
        {
          label: "TELEGRAM_ALLOWED_USER_ID configurado",
          ok: Boolean(integrations.telegram_allowed_user_id_configured)
        },
        {
          label: "GEMINI_API_KEY configurado",
          ok: Boolean(integrations.gemini_api_key_configured)
        }
      ];
      const kv = el("div", { className: "kv-list" });
      rows.forEach(function (r) {
        kv.appendChild(
          el("div", { className: "kv-row" }, [
            el("span", { className: "kv-key", text: r.label }),
            el("span", {
              className: r.ok ? "badge badge-ok" : "badge badge-warn",
              text: r.ok ? "Configurado" : "No configurado"
            })
          ])
        );
      });
      tgBox.appendChild(kv);
    }
  }

  function renderProfileSummary(cv) {
    const box = document.getElementById("profile-summary-box");
    clearEl(box);
    if (!cv) {
      box.appendChild(el("p", { className: "muted", text: "No se encontró el CV maestro." }));
      return;
    }
    const contacto = cv.contacto || {};
    box.appendChild(
      el("div", { className: "kv-list" }, [
        el("div", { className: "kv-row" }, [
          el("span", { className: "kv-key", text: "Profesional" }),
          el("span", { className: "kv-val", text: cv.nombre || "-" })
        ]),
        el("div", { className: "kv-row" }, [
          el("span", { className: "kv-key", text: "Título" }),
          el("span", { className: "kv-val", text: cv.titulo_profesional || "-" })
        ]),
        el("div", { className: "kv-row" }, [
          el("span", { className: "kv-key", text: "Ubicación" }),
          el("span", { className: "kv-val", text: contacto.ubicacion || "-" })
        ]),
        el("div", { className: "kv-row" }, [
          el("span", { className: "kv-key", text: "GitHub" }),
          el("span", { className: "kv-val", text: contacto.github || "No registrado" })
        ])
      ])
    );

    box.appendChild(
      el("div", { className: "stat-grid" }, [
        el("div", { className: "stat-tile" }, [
          el("div", { className: "stat-num", text: String((cv.experiencia || []).length) }),
          el("div", { className: "stat-label", text: "Experiencias" })
        ]),
        el("div", { className: "stat-tile" }, [
          el("div", { className: "stat-num", text: String((cv.educacion || []).length) }),
          el("div", { className: "stat-label", text: "Estudios" })
        ]),
        el("div", { className: "stat-tile" }, [
          el("div", { className: "stat-num", text: String((cv.skills || []).length) }),
          el("div", { className: "stat-label", text: "Categorías Skills" })
        ]),
        el("div", { className: "stat-tile" }, [
          el("div", { className: "stat-num", text: String((cv.certificaciones || []).length) }),
          el("div", { className: "stat-label", text: "Certificaciones" })
        ])
      ])
    );

    renderDocsContact(cv);
  }

  function renderDocsContact(cv) {
    const box = document.getElementById("docs-contact-box");
    if (!box) {
      return;
    }
    clearEl(box);
    const c = (cv && cv.contacto) || {};
    const list = el("div", { className: "kv-list" }, [
      el("div", { className: "kv-row" }, [
        el("span", { className: "kv-key", text: "Correo" }),
        el("span", { className: "kv-val", text: c.email || "-" })
      ]),
      el("div", { className: "kv-row" }, [
        el("span", { className: "kv-key", text: "Teléfono" }),
        el("span", { className: "kv-val", text: c.telefono || "-" })
      ]),
      el("div", { className: "kv-row" }, [
        el("span", { className: "kv-key", text: "Ubicación" }),
        el("span", { className: "kv-val", text: c.ubicacion || "-" })
      ])
    ]);

    function linkRow(label, rawVal) {
      const href = safeExternalUrl(rawVal);
      const valNode = href
        ? el("a", {
            className: "link-safe",
            text: rawVal,
            attrs: { href: href, target: "_blank", rel: "noopener noreferrer" }
          })
        : el("span", { className: "kv-val", text: rawVal || "No configurado" });
      return el("div", { className: "kv-row" }, [
        el("span", { className: "kv-key", text: label }),
        valNode
      ]);
    }

    list.appendChild(linkRow("LinkedIn", c.linkedin));
    list.appendChild(linkRow("GitHub", c.github));
    box.appendChild(list);
  }

  function renderDocsFiles(docsInfo) {
    const box = document.getElementById("docs-files-box");
    if (!box) {
      return;
    }
    clearEl(box);
    const items = [
      { lang: "es", label: "Hoja de Vida en Español", file: "HV_Fredy_Camargo_es.docx", info: docsInfo.es },
      { lang: "en", label: "Resume in English", file: "HV_Fredy_Camargo_en.docx", info: docsInfo.en }
    ];
    items.forEach(function (item) {
      const exists = item.info ? Boolean(item.info.exists) : true;
      const meta = item.info && item.info.exists
        ? "Disponible (" + Math.round((item.info.size_bytes || 0) / 1024) + " KB)"
        : (item.info ? "Aún no generado" : "Listo para descarga si fue generado");
      const downloadBtn = el("a", {
        className: exists ? "btn btn-primary btn-sm" : "btn btn-secondary btn-sm",
        text: "Descargar " + item.lang.toUpperCase(),
        attrs: { href: "/api/docs/" + item.lang + "/download", download: item.file }
      });
      box.appendChild(
        el("div", { className: "doc-item" }, [
          el("div", null, [
            el("div", { className: "kv-val", text: item.label }),
            el("div", { className: "muted", text: item.file + " — " + meta })
          ]),
          downloadBtn
        ])
      );
    });
  }

  function createInputField(labelText, value, onInput, fullWidth, multiline) {
    const wrapper = el("div", { className: fullWidth ? "form-field full" : "form-field" });
    wrapper.appendChild(el("label", { text: labelText }));
    let control;
    if (multiline) {
      control = el("textarea", { className: "input-textarea" });
      control.value = value || "";
    } else {
      control = el("input", { className: "input-text input-text-full", attrs: { type: "text" } });
      control.value = value || "";
    }
    control.addEventListener("input", function (e) {
      onInput(e.target.value);
    });
    wrapper.appendChild(control);
    return wrapper;
  }

  function renderGuidedEditor() {
    const container = document.getElementById("editor-guided-view");
    clearEl(container);
    const cv = state.cvData;
    if (!cv) {
      container.appendChild(el("p", { className: "muted", text: "Cargando datos del CV..." }));
      return;
    }
    cv.contacto = cv.contacto || {};
    cv.experiencia = cv.experiencia || [];
    cv.educacion = cv.educacion || [];
    cv.skills = cv.skills || [];
    cv.idiomas = cv.idiomas || [];
    cv.certificaciones = cv.certificaciones || [];

    // 1. Perfil y Resumen
    const basicSec = el("div", { className: "editor-section" }, [
      el("div", { className: "editor-section-header" }, [el("h3", { text: "Información Principal" })]),
      el("div", { className: "form-grid" }, [
        createInputField("Nombre completo", cv.nombre, function (v) { cv.nombre = v; }, false, false),
        createInputField("Título profesional", cv.titulo_profesional, function (v) { cv.titulo_profesional = v; }, false, false),
        createInputField("Resumen profesional", cv.resumen, function (v) { cv.resumen = v; }, true, true)
      ])
    ]);
    container.appendChild(basicSec);

    // 2. Contacto
    const contactSec = el("div", { className: "editor-section" }, [
      el("div", { className: "editor-section-header" }, [el("h3", { text: "Datos de Contacto" })]),
      el("div", { className: "form-grid" }, [
        createInputField("Correo electrónico", cv.contacto.email, function (v) { cv.contacto.email = v; }, false, false),
        createInputField("Teléfono", cv.contacto.telefono, function (v) { cv.contacto.telefono = v; }, false, false),
        createInputField("Ubicación", cv.contacto.ubicacion, function (v) { cv.contacto.ubicacion = v; }, false, false),
        createInputField("LinkedIn", cv.contacto.linkedin, function (v) { cv.contacto.linkedin = v; }, false, false),
        createInputField("GitHub (ej: github.com/fredy-camargo)", cv.contacto.github, function (v) { cv.contacto.github = v; }, true, false)
      ])
    ]);
    container.appendChild(contactSec);

    // 3. Experiencia
    const expSec = el("div", { className: "editor-section" });
    expSec.appendChild(
      el("div", { className: "editor-section-header" }, [
        el("h3", { text: "Experiencia Laboral (" + cv.experiencia.length + ")" }),
        el("button", {
          className: "btn btn-secondary btn-sm",
          text: "+ Agregar Experiencia",
          attrs: { type: "button" },
          on: {
            click: function () {
              cv.experiencia.unshift({
                cargo: "",
                empresa: "",
                ubicacion: "",
                fecha_inicio: "",
                fecha_fin: "",
                logros: [""]
              });
              renderGuidedEditor();
            }
          }
        })
      ])
    );
    cv.experiencia.forEach(function (exp, idx) {
      exp.logros = exp.logros || [];
      const card = el("div", { className: "subcard" }, [
        el("div", { className: "subcard-head" }, [
          el("span", { text: "#" + (idx + 1) + " — " + (exp.cargo || "Nuevo cargo") }),
          el("button", {
            className: "btn btn-danger btn-sm",
            text: "Eliminar",
            attrs: { type: "button" },
            on: {
              click: function () {
                cv.experiencia.splice(idx, 1);
                renderGuidedEditor();
              }
            }
          })
        ]),
        el("div", { className: "form-grid" }, [
          createInputField("Cargo", exp.cargo, function (v) { exp.cargo = v; }, false, false),
          createInputField("Empresa", exp.empresa, function (v) { exp.empresa = v; }, false, false),
          createInputField("Ubicación", exp.ubicacion, function (v) { exp.ubicacion = v; }, false, false),
          createInputField("Fecha inicio (AAAA-MM)", exp.fecha_inicio, function (v) { exp.fecha_inicio = v; }, false, false),
          createInputField("Fecha fin (AAAA-MM o presente/present)", exp.fecha_fin, function (v) { exp.fecha_fin = v; }, false, false)
        ])
      ]);

      const logrosWrap = el("div", { className: "form-field full" });
      logrosWrap.style.marginTop = "10px";
      logrosWrap.appendChild(el("label", { text: "Logros STAR / ACE" }));
      exp.logros.forEach(function (logro, lIdx) {
        const ta = el("textarea", { className: "input-textarea" });
        ta.value = logro;
        ta.addEventListener("input", function (e) {
          exp.logros[lIdx] = e.target.value;
        });
        logrosWrap.appendChild(
          el("div", { className: "list-item-row" }, [
            ta,
            el("button", {
              className: "btn btn-secondary btn-sm",
              text: "Quitar",
              attrs: { type: "button" },
              on: {
                click: function () {
                  exp.logros.splice(lIdx, 1);
                  renderGuidedEditor();
                }
              }
            })
          ])
        );
      });
      logrosWrap.appendChild(
        el("button", {
          className: "btn btn-secondary btn-sm",
          text: "+ Agregar Logro",
          attrs: { type: "button" },
          on: {
            click: function () {
              exp.logros.push("");
              renderGuidedEditor();
            }
          }
        })
      );
      card.appendChild(logrosWrap);
      expSec.appendChild(card);
    });
    container.appendChild(expSec);

    // 4. Educación
    const eduSec = el("div", { className: "editor-section" });
    eduSec.appendChild(
      el("div", { className: "editor-section-header" }, [
        el("h3", { text: "Educación (" + cv.educacion.length + ")" }),
        el("button", {
          className: "btn btn-secondary btn-sm",
          text: "+ Agregar Estudio",
          attrs: { type: "button" },
          on: {
            click: function () {
              cv.educacion.unshift({
                titulo: "",
                institucion: "",
                ubicacion: "",
                fecha_inicio: "",
                fecha_fin: "",
                detalles: []
              });
              renderGuidedEditor();
            }
          }
        })
      ])
    );
    cv.educacion.forEach(function (edu, idx) {
      edu.detalles = edu.detalles || [];
      const card = el("div", { className: "subcard" }, [
        el("div", { className: "subcard-head" }, [
          el("span", { text: "#" + (idx + 1) + " — " + (edu.titulo || "Nuevo título") }),
          el("button", {
            className: "btn btn-danger btn-sm",
            text: "Eliminar",
            attrs: { type: "button" },
            on: {
              click: function () {
                cv.educacion.splice(idx, 1);
                renderGuidedEditor();
              }
            }
          })
        ]),
        el("div", { className: "form-grid" }, [
          createInputField("Título", edu.titulo, function (v) { edu.titulo = v; }, false, false),
          createInputField("Institución", edu.institucion, function (v) { edu.institucion = v; }, false, false),
          createInputField("Ubicación", edu.ubicacion, function (v) { edu.ubicacion = v; }, false, false),
          createInputField("Fecha inicio", edu.fecha_inicio, function (v) { edu.fecha_inicio = v; }, false, false),
          createInputField("Fecha fin", edu.fecha_fin, function (v) { edu.fecha_fin = v; }, false, false),
          createInputField(
            "Detalles (separados por ; )",
            edu.detalles.join("; "),
            function (v) {
              edu.detalles = v
                .split(";")
                .map(function (s) { return s.trim(); })
                .filter(Boolean);
            },
            true,
            false
          )
        ])
      ]);
      eduSec.appendChild(card);
    });
    container.appendChild(eduSec);

    // 5. Skills
    const skillSec = el("div", { className: "editor-section" });
    skillSec.appendChild(
      el("div", { className: "editor-section-header" }, [
        el("h3", { text: "Habilidades por Categoría (" + cv.skills.length + ")" }),
        el("button", {
          className: "btn btn-secondary btn-sm",
          text: "+ Agregar Categoría",
          attrs: { type: "button" },
          on: {
            click: function () {
              cv.skills.push({ categoria: "", habilidades: [] });
              renderGuidedEditor();
            }
          }
        })
      ])
    );
    cv.skills.forEach(function (sk, idx) {
      sk.habilidades = sk.habilidades || [];
      skillSec.appendChild(
        el("div", { className: "subcard" }, [
          el("div", { className: "subcard-head" }, [
            el("span", { text: sk.categoria || "Nueva categoría" }),
            el("button", {
              className: "btn btn-danger btn-sm",
              text: "Eliminar",
              attrs: { type: "button" },
              on: {
                click: function () {
                  cv.skills.splice(idx, 1);
                  renderGuidedEditor();
                }
              }
            })
          ]),
          el("div", { className: "form-grid" }, [
            createInputField("Categoría", sk.categoria, function (v) { sk.categoria = v; }, false, false),
            createInputField(
              "Habilidades (separadas por coma)",
              sk.habilidades.join(", "),
              function (v) {
                sk.habilidades = v
                  .split(",")
                  .map(function (s) { return s.trim(); })
                  .filter(Boolean);
              },
              true,
              true
            )
          ])
        ])
      );
    });
    container.appendChild(skillSec);

    // 6. Idiomas y Certificaciones
    const extraSec = el("div", { className: "editor-section" });
    extraSec.appendChild(
      el("div", { className: "editor-section-header" }, [
        el("h3", { text: "Idiomas (" + cv.idiomas.length + ")" }),
        el("button", {
          className: "btn btn-secondary btn-sm",
          text: "+ Agregar Idioma",
          attrs: { type: "button" },
          on: {
            click: function () {
              cv.idiomas.push({ nombre: "", nivel: "" });
              renderGuidedEditor();
            }
          }
        })
      ])
    );
    cv.idiomas.forEach(function (lang, idx) {
      extraSec.appendChild(
        el("div", { className: "subcard" }, [
          el("div", { className: "subcard-head" }, [
            el("span", { text: lang.nombre || "Nuevo idioma" }),
            el("button", {
              className: "btn btn-danger btn-sm",
              text: "Eliminar",
              attrs: { type: "button" },
              on: {
                click: function () {
                  cv.idiomas.splice(idx, 1);
                  renderGuidedEditor();
                }
              }
            })
          ]),
          el("div", { className: "form-grid" }, [
            createInputField("Idioma", lang.nombre, function (v) { lang.nombre = v; }, false, false),
            createInputField("Nivel MCER", lang.nivel, function (v) { lang.nivel = v; }, false, false)
          ])
        ])
      );
    });

    extraSec.appendChild(
      el("div", { className: "editor-section-header" }, [
        el("h3", { text: "Certificaciones (" + cv.certificaciones.length + ")" }),
        el("button", {
          className: "btn btn-secondary btn-sm",
          text: "+ Agregar Certificación",
          attrs: { type: "button" },
          on: {
            click: function () {
              cv.certificaciones.push({ nombre: "", emisor: "", fecha: "" });
              renderGuidedEditor();
            }
          }
        })
      ])
    );
    cv.certificaciones.forEach(function (cert, idx) {
      extraSec.appendChild(
        el("div", { className: "subcard" }, [
          el("div", { className: "subcard-head" }, [
            el("span", { text: cert.nombre || "Nueva certificación" }),
            el("button", {
              className: "btn btn-danger btn-sm",
              text: "Eliminar",
              attrs: { type: "button" },
              on: {
                click: function () {
                  cv.certificaciones.splice(idx, 1);
                  renderGuidedEditor();
                }
              }
            })
          ]),
          el("div", { className: "form-grid" }, [
            createInputField("Nombre", cert.nombre, function (v) { cert.nombre = v; }, false, false),
            createInputField("Emisor", cert.emisor, function (v) { cert.emisor = v; }, false, false),
            createInputField("Fecha (AAAA-MM)", cert.fecha, function (v) { cert.fecha = v; }, false, false)
          ])
        ])
      );
    });
    container.appendChild(extraSec);
  }

  function syncJsonTextareaFromData() {
    const ta = document.getElementById("cv-json-textarea");
    if (ta && state.cvData) {
      ta.value = JSON.stringify(state.cvData, null, 2);
    }
  }

  function setEditorMode(mode) {
    const guidedView = document.getElementById("editor-guided-view");
    const jsonView = document.getElementById("editor-json-view");
    const btnGuided = document.getElementById("btn-mode-guided");
    const btnJson = document.getElementById("btn-mode-json");

    if (mode === "json") {
      syncJsonTextareaFromData();
      guidedView.classList.add("hidden");
      jsonView.classList.remove("hidden");
      btnJson.className = "btn btn-sm btn-primary";
      btnGuided.className = "btn btn-sm btn-secondary";
      state.editorMode = "json";
    } else {
      if (state.editorMode === "json") {
        const ta = document.getElementById("cv-json-textarea");
        try {
          state.cvData = JSON.parse(ta.value);
        } catch (err) {
          showToast("El JSON contiene errores de sintaxis: " + err.message, "err");
          return;
        }
      }
      renderGuidedEditor();
      jsonView.classList.add("hidden");
      guidedView.classList.remove("hidden");
      btnGuided.className = "btn btn-sm btn-primary";
      btnJson.className = "btn btn-sm btn-secondary";
      state.editorMode = "guided";
    }
  }

  async function loadCv(lang) {
    const targetLang = lang || state.currentLang;
    state.currentLang = targetLang;
    try {
      const cv = await apiFetch("/api/cv/" + encodeURIComponent(targetLang));
      state.cvData = cv;
      if (targetLang === "es") {
        renderProfileSummary(cv);
      }
      renderGuidedEditor();
      syncJsonTextareaFromData();
    } catch (err) {
      showToast("No se pudo cargar CV (" + targetLang.toUpperCase() + "): " + err.message, "err");
    }
  }

  async function saveCv(alsoGenerateDocs) {
    let payload = state.cvData;
    if (state.editorMode === "json") {
      const ta = document.getElementById("cv-json-textarea");
      try {
        payload = JSON.parse(ta.value);
        state.cvData = payload;
      } catch (err) {
        showToast("JSON inválido: " + err.message, "err");
        return;
      }
    }
    try {
      const res = await apiFetch("/api/cv/" + encodeURIComponent(state.currentLang), {
        method: "PUT",
        body: payload
      });
      showToast(res.message || "CV guardado correctamente.", "ok");
      if (state.currentLang === "es") {
        renderProfileSummary(payload);
      }
      if (alsoGenerateDocs) {
        const docRes = await apiFetch("/api/actions/generate-docs", { method: "POST" });
        showToast(docRes.message || "Documentos Word regenerados.", "ok");
      }
      await refreshStatus();
    } catch (err) {
      showToast("Error al guardar CV: " + err.message, "err");
    }
  }

  async function loadDiff() {
    const box = document.getElementById("diff-preview-box");
    clearEl(box);
    try {
      const data = await apiFetch("/api/diff");
      const diff = data.diff;
      if (!data.exists || !diff) {
        box.appendChild(el("p", { className: "muted", text: data.message || "No hay cambios propuestos pendientes." }));
        return;
      }
      box.appendChild(
        el("div", { className: "kv-list" }, [
          el("div", { className: "kv-row" }, [
            el("span", { className: "kv-key", text: "Portal objetivo" }),
            el("span", { className: "kv-val", text: diff.portal || "-" })
          ]),
          el("div", { className: "kv-row" }, [
            el("span", { className: "kv-key", text: "Generado en" }),
            el("span", { className: "kv-val", text: diff.timestamp || "-" })
          ])
        ])
      );
      const changes = Array.isArray(diff.changes) ? diff.changes : [];
      if (changes.length === 0) {
        box.appendChild(el("p", { className: "muted", text: "El diff no contiene cambios listados." }));
        return;
      }
      changes.forEach(function (ch) {
        const ul = el("ul", { className: "diff-list" });
        const proposed = Array.isArray(ch.proposed) ? ch.proposed : [ch.proposed];
        proposed.forEach(function (item) {
          ul.appendChild(el("li", { text: typeof item === "string" ? item : JSON.stringify(item) }));
        });
        box.appendChild(
          el("div", { className: "diff-change" }, [
            el("strong", { text: "Sección: " + (ch.section || "-") + " (" + (ch.action || "update") + ")" }),
            ul
          ])
        );
      });
    } catch (err) {
      box.appendChild(el("p", { className: "muted", text: "Error al cargar diff: " + err.message }));
    }
  }

  async function triggerPortalSync(portal, dryRun) {
    const confirmCheckbox = document.getElementById("chk-confirm-" + portal);
    const confirmed = Boolean(confirmCheckbox && confirmCheckbox.checked);
    try {
      showToast((dryRun ? "Generando preview dry-run para " : "Sincronizando ") + portal + "...", "info");
      const res = await apiFetch("/api/actions/sync/" + encodeURIComponent(portal), {
        method: "POST",
        body: {
          dry_run: dryRun,
          confirm: dryRun ? false : confirmed,
          lang: "es"
        }
      });
      showToast(res.message || "Operación completada en " + portal + ".", "ok");
      await loadDiff();
      await refreshStatus();
      await loadLogs();
    } catch (err) {
      showToast("Sincronización " + portal + ": " + err.message, "err");
    }
  }

  function renderAuditResult(data) {
    const box = document.getElementById("audit-result-box");
    clearEl(box);
    const score = typeof data.ats_score === "number" ? data.ats_score : (typeof data.score === "number" ? data.score : null);
    if (score !== null) {
      box.appendChild(
        el("div", { className: "kv-row" }, [
          el("span", { className: "kv-key", text: "Puntaje ATS Estimado" }),
          el("span", { className: "kv-val", text: score + " / 100" })
        ])
      );
      const fill = el("div", { className: "score-bar-fill" });
      fill.style.width = Math.max(0, Math.min(100, score)) + "%";
      box.appendChild(el("div", { className: "score-bar-wrap" }, [fill]));
    }

    if (data.summary && typeof data.summary === "string") {
      box.appendChild(el("p", { text: data.summary }));
    }

    const kvRows = [];
    if (typeof data.metrics_count === "number") {
      kvRows.push(["Logros con métricas", String(data.metrics_count)]);
    }
    if (typeof data.action_verbs_ratio === "number") {
      kvRows.push(["Verbos de acción fuerte", Math.round(data.action_verbs_ratio * 100) + "%"]);
    }
    if (typeof data.has_linkedin === "boolean") {
      kvRows.push(["LinkedIn en contacto", data.has_linkedin ? "Sí" : "No"]);
    }
    if (typeof data.has_github === "boolean") {
      kvRows.push(["GitHub en contacto", data.has_github ? "Sí" : "No"]);
    }
    if (data.es_en_consistency && typeof data.es_en_consistency === "object") {
      kvRows.push(["Consistencia ES / EN", data.es_en_consistency.is_consistent ? "Consistente" : "Con diferencias"]);
    }
    if (data.source) {
      kvRows.push(["Motor de análisis", String(data.source)]);
    }
    if (kvRows.length > 0) {
      const mGrid = el("div", { className: "kv-list" });
      kvRows.forEach(function (pair) {
        mGrid.appendChild(
          el("div", { className: "kv-row" }, [
            el("span", { className: "kv-key", text: pair[0] }),
            el("span", { className: "kv-val", text: pair[1] })
          ])
        );
      });
      box.appendChild(mGrid);
    }

    function renderStringList(title, items) {
      if (!Array.isArray(items) || items.length === 0) {
        return;
      }
      box.appendChild(el("h3", { text: title }));
      const ul = el("ul", { className: "diff-list" });
      items.forEach(function (it) {
        ul.appendChild(el("li", { text: typeof it === "string" ? it : JSON.stringify(it) }));
      });
      box.appendChild(ul);
    }

    renderStringList("Hallazgos Clave", data.findings || data.hallazgos);
    renderStringList("Propuestas de Mejora", data.proposals || data.propuestas || data.recommendations);
    if (data.ai_insights) {
      box.appendChild(el("h3", { text: "Análisis Ampliado" }));
      box.appendChild(el("p", { text: data.ai_insights }));
    }
  }

  function renderSecurityResult(data) {
    const box = document.getElementById("security-result-box");
    clearEl(box);
    const passed = Boolean(data.passed);
    box.appendChild(
      el("div", { className: "kv-row" }, [
        el("span", { className: "kv-key", text: "Resultado Global OWASP 2025" }),
        el("span", {
          className: passed ? "badge badge-ok" : "badge badge-err",
          text: passed ? "APROBADO" : "HALLAZGOS DETECTADOS"
        })
      ])
    );

    const checks = Array.isArray(data.checks) ? data.checks : [];
    if (checks.length > 0) {
      const list = el("div");
      list.style.marginTop = "10px";
      checks.forEach(function (chk) {
        const ok = chk.passed !== undefined ? Boolean(chk.passed) : chk.status === "pass";
        list.appendChild(
          el("div", { className: "check-row" }, [
            el("span", { text: chk.name || chk.check || chk.id || "Verificación" }),
            el("span", {
              className: ok ? "badge badge-ok" : "badge badge-err",
              text: ok ? "OK" : "FALLO"
            })
          ])
        );
      });
      box.appendChild(list);
    }

    const findings = Array.isArray(data.findings) ? data.findings : [];
    if (findings.length > 0) {
      box.appendChild(el("h3", { text: "Detalles / Hallazgos" }));
      const ul = el("ul", { className: "diff-list" });
      findings.forEach(function (f) {
        ul.appendChild(el("li", { text: typeof f === "string" ? f : JSON.stringify(f) }));
      });
      box.appendChild(ul);
    }
  }

  async function runAudit(lang) {
    const targetLang = lang || document.getElementById("audit-lang-select").value || "es";
    try {
      showToast("Ejecutando auditoría ATS (" + targetLang.toUpperCase() + ")...", "info");
      const data = await apiFetch("/api/actions/audit", {
        method: "POST",
        body: { lang: targetLang }
      });
      const result = data.audit || data;
      renderAuditResult(result);
      showToast("Auditoría ATS completada.", "ok");
      return result;
    } catch (err) {
      showToast("Error en auditoría ATS: " + err.message, "err");
      return null;
    }
  }

  async function runSecurity() {
    try {
      showToast("Ejecutando escaneo de seguridad OWASP 2025...", "info");
      const data = await apiFetch("/api/security/scan", { method: "POST" });
      const result = data.scan || data;
      renderSecurityResult(result);
      showToast(result.passed ? "Escaneo de seguridad aprobado." : "Escaneo completado con hallazgos.", result.passed ? "ok" : "err");
      return result;
    } catch (err) {
      showToast("Error en escaneo de seguridad: " + err.message, "err");
      return null;
    }
  }

  function renderLogs() {
    const pre = document.getElementById("logs-viewer");
    const filterInput = document.getElementById("logs-filter-input");
    const term = filterInput ? filterInput.value.trim().toLowerCase() : "";
    const filtered = term
      ? state.logsLines.filter(function (line) { return line.toLowerCase().indexOf(term) !== -1; })
      : state.logsLines;
    pre.textContent = filtered.length > 0 ? filtered.join("\n") : "No hay registros disponibles con el filtro actual.";
  }

  async function loadLogs() {
    try {
      const data = await apiFetch("/api/logs");
      state.logsLines = Array.isArray(data.logs) ? data.logs : [];
      renderLogs();
    } catch (err) {
      document.getElementById("logs-viewer").textContent = "Error cargando logs: " + err.message;
    }
  }

  async function refreshStatus() {
    try {
      const data = await apiFetch("/api/status");
      renderStatus(data);
    } catch (err) {
      showToast("No se pudo obtener el estado del proyecto: " + err.message, "err");
    }
  }

  function setQuickBanner(text) {
    const banner = document.getElementById("quick-action-output");
    banner.textContent = text;
    banner.classList.remove("hidden");
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        switchTab(btn.getAttribute("data-tab"));
      });
    });

    document.getElementById("btn-refresh-all").addEventListener("click", async function () {
      await Promise.all([loadHealth(), refreshStatus(), loadCv("es"), loadDiff(), loadLogs()]);
      showToast("Panel actualizado.", "ok");
    });

    document.getElementById("btn-quick-translate").addEventListener("click", async function () {
      try {
        setQuickBanner("Ejecutando traducción y optimización ATS (ES -> EN)...");
        const res = await apiFetch("/api/actions/translate", { method: "POST" });
        setQuickBanner(res.message || "Traducción completada.");
        showToast("Traducción completada.", "ok");
        await refreshStatus();
        await loadLogs();
      } catch (err) {
        setQuickBanner("Error en traducción: " + err.message);
        showToast("Error en traducción: " + err.message, "err");
      }
    });

    document.getElementById("btn-quick-docs").addEventListener("click", async function () {
      try {
        setQuickBanner("Generando documentos Word (.docx)...");
        const res = await apiFetch("/api/actions/generate-docs", { method: "POST" });
        setQuickBanner(res.message || "Documentos Word generados correctamente.");
        showToast("Documentos Word generados.", "ok");
        await refreshStatus();
        await loadLogs();
      } catch (err) {
        setQuickBanner("Error generando documentos: " + err.message);
        showToast("Error generando documentos: " + err.message, "err");
      }
    });

    document.getElementById("btn-quick-audit").addEventListener("click", async function () {
      const audit = await runAudit("es");
      if (audit) {
        switchTab("auditoria");
      }
    });

    document.getElementById("btn-quick-scan").addEventListener("click", async function () {
      const scan = await runSecurity();
      if (scan) {
        switchTab("auditoria");
      }
    });

    document.getElementById("editor-lang-select").addEventListener("change", function (e) {
      loadCv(e.target.value);
    });
    document.getElementById("btn-mode-guided").addEventListener("click", function () { setEditorMode("guided"); });
    document.getElementById("btn-mode-json").addEventListener("click", function () { setEditorMode("json"); });
    document.getElementById("btn-cv-reload").addEventListener("click", function () { loadCv(state.currentLang); });
    document.getElementById("btn-cv-save").addEventListener("click", function () { saveCv(false); });
    document.getElementById("btn-cv-save-docs").addEventListener("click", function () { saveCv(true); });

    document.getElementById("btn-docs-regenerate").addEventListener("click", async function () {
      try {
        const res = await apiFetch("/api/actions/generate-docs", { method: "POST" });
        showToast(res.message || "Documentos regenerados.", "ok");
        await refreshStatus();
      } catch (err) {
        showToast("Error al regenerar documentos: " + err.message, "err");
      }
    });

    document.getElementById("btn-linkedin-dryrun").addEventListener("click", function () { triggerPortalSync("linkedin", true); });
    document.getElementById("btn-linkedin-sync").addEventListener("click", function () { triggerPortalSync("linkedin", false); });
    document.getElementById("btn-indeed-dryrun").addEventListener("click", function () { triggerPortalSync("indeed", true); });
    document.getElementById("btn-indeed-sync").addEventListener("click", function () { triggerPortalSync("indeed", false); });
    document.getElementById("btn-refresh-diff").addEventListener("click", loadDiff);

    document.getElementById("btn-run-audit").addEventListener("click", function () { runAudit(); });
    document.getElementById("btn-run-security").addEventListener("click", runSecurity);

    document.getElementById("btn-refresh-telegram").addEventListener("click", refreshStatus);
    document.getElementById("btn-refresh-logs").addEventListener("click", loadLogs);
    document.getElementById("logs-filter-input").addEventListener("input", renderLogs);
  }

  document.addEventListener("DOMContentLoaded", async function () {
    bindEvents();
    await Promise.all([loadHealth(), refreshStatus(), loadCv("es"), loadDiff(), loadLogs()]);
  });
})();
