async function api(path, { method = "GET", body } = {}) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  const text = await res.text();
  let data;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const msg = data?.error || data?.detail || JSON.stringify(data);
    throw new Error(`${res.status} ${res.statusText}: ${msg}`);
  }
  return data;
}

function $(id) {
  return document.getElementById(id);
}

function log(obj) {
  const out = $("output");
  const line = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2);
  out.value = `${line}\n\n${out.value}`.slice(0, 20000);
}

function setApiStatus(ok, msg) {
  const el = $("apiStatus");
  el.textContent = msg;
  el.classList.toggle("ok", ok);
  el.classList.toggle("bad", !ok);
}

async function refreshDoctors() {
  const data = await api("/api/doctors");
  const sel = $("doctorSelect");
  sel.innerHTML = "";
  for (const d of data.doctors) {
    const opt = document.createElement("option");
    opt.value = String(d.id);
    opt.textContent = `#${d.id} ${d.name}${d.department ? " (" + d.department + ")" : ""}`;
    sel.appendChild(opt);
  }
  return data.doctors;
}

async function refreshSlots() {
  const doctorId = $("doctorSelect").value;
  const date = $("slotDate").value.trim();
  const params = new URLSearchParams();
  if (doctorId) params.set("doctor_id", doctorId);
  if (date) params.set("date", date);

  const data = await api(`/api/slots?${params.toString()}`);

  const slotSel = $("slotSelect");
  const desiredSel = $("desiredSlotSelect");

  slotSel.innerHTML = "";
  desiredSel.innerHTML = '<option value="">(none)</option>';

  for (const s of data.slots) {
    const label = `#${s.id} doc=${s.doctor_id} ${s.date} ${s.start_time}-${s.end_time} cap=${s.capacity} delay=${s.delay_minutes}`;
    {
      const opt = document.createElement("option");
      opt.value = String(s.id);
      opt.textContent = label;
      slotSel.appendChild(opt);
    }
    {
      const opt2 = document.createElement("option");
      opt2.value = String(s.id);
      opt2.textContent = label;
      desiredSel.appendChild(opt2);
    }
  }
  return data.slots;
}

async function boot() {
  try {
    const index = await api("/");
    setApiStatus(true, "API: ok");
    log(index);
  } catch (e) {
    setApiStatus(false, "API: error");
    log(String(e));
  }

  const d = new Date();
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const today = `${yyyy}-${mm}-${dd}`;
  $("slotDate").value = today;

  await refreshDoctors().catch((e) => log(String(e)));
  await refreshSlots().catch((e) => log(String(e)));
}

document.addEventListener("DOMContentLoaded", () => {
  $("refreshBtn").addEventListener("click", async () => {
    try {
      await refreshDoctors();
      await refreshSlots();
      log("Refreshed doctors + slots");
    } catch (e) {
      log(String(e));
    }
  });

  $("doctorSelect").addEventListener("change", async () => {
    try {
      await refreshSlots();
    } catch (e) {
      log(String(e));
    }
  });

  $("createDoctorBtn").addEventListener("click", async () => {
    try {
      const name = $("doctorName").value.trim();
      const department = $("doctorDept").value.trim();
      const data = await api("/api/doctors", { method: "POST", body: { name, department, is_active: true } });
      log(data);
      await refreshDoctors();
    } catch (e) {
      log(String(e));
    }
  });

  $("createSlotBtn").addEventListener("click", async () => {
    try {
      const doctor_id = Number($("doctorSelect").value);
      const date = $("slotDate").value.trim();
      const start_time = $("slotStart").value.trim();
      const end_time = $("slotEnd").value.trim();
      const capacity = Number($("slotCap").value);
      const delay_minutes = Number($("slotDelay").value);
      const data = await api("/api/slots", {
        method: "POST",
        body: { doctor_id, date, start_time, end_time, capacity, delay_minutes },
      });
      log(data);
      await refreshSlots();
    } catch (e) {
      log(String(e));
    }
  });

  $("requestTokenBtn").addEventListener("click", async () => {
    try {
      const doctor_id = Number($("doctorSelect").value);
      const source = $("tokenSource").value;
      const patient_ref = $("patientRef").value.trim();
      const date = $("tokenDate").value.trim();
      const desired_slot_id = $("desiredSlotSelect").value ? Number($("desiredSlotSelect").value) : undefined;

      const body = { doctor_id, source, patient_ref };
      if (date) body.date = date;
      if (desired_slot_id !== undefined) body.desired_slot_id = desired_slot_id;

      const data = await api("/api/tokens/request", { method: "POST", body });
      log(data);
      if (data?.result?.token_id) $("tokenId").value = String(data.result.token_id);
    } catch (e) {
      log(String(e));
    }
  });

  $("cancelBtn").addEventListener("click", async () => {
    try {
      const tokenId = Number($("tokenId").value);
      const data = await api(`/api/tokens/${tokenId}/cancel`, { method: "POST" });
      log(data);
    } catch (e) {
      log(String(e));
    }
  });

  $("noShowBtn").addEventListener("click", async () => {
    try {
      const tokenId = Number($("tokenId").value);
      const data = await api(`/api/tokens/${tokenId}/no_show`, { method: "POST" });
      log(data);
    } catch (e) {
      log(String(e));
    }
  });

  $("emergencyBtn").addEventListener("click", async () => {
    try {
      const slotId = Number($("slotSelect").value);
      const patient_ref = $("emergencyRef").value.trim();
      const data = await api(`/api/slots/${slotId}/emergency`, { method: "POST", body: { patient_ref } });
      log(data);
    } catch (e) {
      log(String(e));
    }
  });

  $("rosterBtn").addEventListener("click", async () => {
    try {
      const slotId = Number($("slotSelect").value);
      const data = await api(`/api/slots/${slotId}/roster`);
      log(data);
    } catch (e) {
      log(String(e));
    }
  });

  boot();
});


