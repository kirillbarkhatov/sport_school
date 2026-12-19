/**
 * Вид тренера (BL-60, C5): занятия на сегодня с отметкой посещаемости, группы со статусами документов сезона,
 * ближайшие старты. Включает владелец клуба флагом организации.
 */
import { useCallback, useEffect, useState } from "react";
import type { AttendanceStatus, CoachOverview } from "./api";
import { formatDate, STATUS_CLASS, useManage } from "./context";
import { errorText } from "./hooks";

const MARKS: [AttendanceStatus, string][] = [
  ["confirmed", "Был"],
  ["declined", "Не был"],
  ["unknown", "—"],
];

export function CoachPage() {
  const { api, toast } = useManage();
  const [data, setData] = useState<CoachOverview | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    api
      .coach()
      .then(setData)
      .catch((e) => setError(errorText(e)));
  }, [api]);
  useEffect(load, [load]);
  if (!data) return error ? <div className="err" role="alert">{error}</div> : <div className="loading">Загрузка…</div>;

  const mark = async (classId: number, athleteId: number, status: AttendanceStatus) => {
    try {
      await api.markAttendance(classId, athleteId, status);
      setData((d) =>
        d && {
          ...d,
          today: d.today.map((c) =>
            c.id !== classId ? c : { ...c, attendees: c.attendees.map((a) => (a.athlete_id === athleteId ? { ...a, status } : a)) },
          ),
        },
      );
    } catch (e) {
      toast(errorText(e));
    }
  };

  return (
    <>
      <h1>Сегодня</h1>
      {data.today.length === 0 && <div className="empty">Занятий сегодня нет</div>}
      {data.today.map((c) => (
        <section className="card" key={c.id} style={{ flexDirection: "column", alignItems: "stretch", marginBottom: 12 }}>
          <div>
            <b>
              {new Date(c.start).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })} · {c.group}
            </b>
            <small className="muted" style={{ display: "block" }}>
              {c.location} · {c.duration} мин
            </small>
          </div>
          {c.attendees.map((a) => (
            <div className="doc" key={a.athlete_id}>
              <div className="t">{a.name}</div>
              <div className="seg" role="radiogroup" aria-label={`Посещаемость: ${a.name}`}>
                {MARKS.map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    role="radio"
                    aria-checked={a.status === value}
                    aria-label={`${a.name}: ${label === "—" ? "нет отметки" : label}`}
                    className={a.status === value ? "on" : ""}
                    onClick={() => mark(c.id, a.athlete_id, value)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </section>
      ))}

      <h2 style={{ fontSize: 16, marginTop: 24 }}>Мои группы</h2>
      {data.groups.length === 0 && <div className="empty">Групп нет</div>}
      {data.groups.map((g) => (
        <section className="card" key={g.id} style={{ flexDirection: "column", alignItems: "stretch", marginBottom: 12 }}>
          <b>
            {g.name} · {g.athletes.length}
          </b>
          {g.athletes.map((a) => (
            <div className="doc" key={a.id}>
              <div className="t">{a.name}</div>
              <div className="tags">
                {a.documents
                  .filter((d) => d.status !== "ok")
                  .map((d) => (
                    <span key={d.type} className={`pill ${STATUS_CLASS[d.status] ?? "none"}`} title={d.label}>
                      {d.label}: {d.text}
                    </span>
                  ))}
                {a.documents.every((d) => d.status === "ok") && <span className="pill ok">документы в порядке</span>}
              </div>
            </div>
          ))}
        </section>
      ))}

      {data.starts.length > 0 && (
        <>
          <h2 style={{ fontSize: 16, marginTop: 24 }}>Ближайшие старты</h2>
          <div className="tl">
            {data.starts.map((s) => (
              <div key={s.id}>
                <div className="t">
                  <b>{s.name}</b>
                  <small>
                    {formatDate(s.date)} · {s.athletes.join(", ")}
                  </small>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
    </>
  );
}
