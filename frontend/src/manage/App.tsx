import { useCallback, useEffect, useMemo, useState } from "react";
import { NavLink, Route, Routes, useNavigate, useParams } from "react-router";
import { csrfToken, ManageApi, ManageApiError, type Me } from "./api";
import { AthleteDrawer } from "./AthleteCard";
import { Ctx } from "./context";
import { Icon } from "../shared/icons";
import { RosterPage } from "./Roster";
import { ExportsPage, FilesPage, FormerPage, TransferPage } from "./Sections";
import { AccessPage, ReviewPage } from "./Staff";
import { CoachPage } from "./Coach";
import { Select } from "./Select";

type Theme = "auto" | "light" | "dark";
const THEME_KEY = "manage-theme"; // только оформление, без данных
let toastTimerId: number | undefined;

function applyTheme(theme: Theme) {
  if (theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
}

export function ManageApp({ api = new ManageApi() }: { api?: ManageApi }) {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [season, setSeason] = useState("");
  const [toastState, setToastState] = useState<{ text: string; undo?: () => void } | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [theme, setTheme] = useState<Theme>(() => (localStorage.getItem(THEME_KEY) as Theme) || "auto");

  useEffect(() => {
    api
      .me()
      .then((data) => {
        setMe(data);
        setSeason(data.current_season.value);
      })
      .catch((e: unknown) => setError(e instanceof ManageApiError ? e.message : "Не удалось загрузить"));
  }, [api]);

  useEffect(() => {
    applyTheme(theme);
    localStorage.setItem(THEME_KEY, theme);
  }, [theme]);

  const toast = useCallback((text: string, undo?: () => void) => {
    window.clearTimeout(toastTimerId);
    setToastState({ text, undo });
    toastTimerId = window.setTimeout(() => setToastState(null), undo ? 8000 : 4000);
  }, []);

  const value = useMemo(
    () =>
      me
        ? { api, me, season, setSeason, readOnly: season !== me.current_season.value, toast }
        : null,
    [api, me, season, toast],
  );

  if (error) return <main><div className="err" role="alert">{error}</div></main>;
  if (!value || !me) return <div className="loading">Загрузка…</div>;

  const seasonOptions = me.seasons.map((s, i) => ({
    value: s.value,
    label: i === 0 ? `Текущий сезон ${s.label}` : `Сезон ${s.label}`,
    hint: i === 0 ? "" : "просмотр",
  }));

  return (
    <Ctx.Provider value={value}>
      <header>
        <div className="top">
          <div className="brand">
            <span className="logo"><Icon name="ski" /></span>
            {me.organization.name}
          </div>
          <div style={{ width: 240 }} className="season-select">
            <Select label="Сезон" options={seasonOptions} value={season} onChange={setSeason} searchable={false} />
          </div>
          <span className="sp" />
          <button
            type="button"
            className="hbtn"
            aria-label="Тема оформления"
            onClick={() => setTheme(theme === "dark" ? "light" : theme === "light" ? "auto" : "dark")}
            title={theme === "auto" ? "Тема: как в системе" : theme === "dark" ? "Тема: тёмная" : "Тема: светлая"}
          >
            <Icon name={theme === "dark" ? "moon" : "sun"} />
          </button>
          <div className={`dd ${menuOpen ? "open" : ""}`}>
            <button type="button" className="hbtn" aria-expanded={menuOpen} onClick={() => setMenuOpen(!menuOpen)}>
              <Icon name="user" />
              <span>{me.user.name}</span>
              <Icon name="down" />
            </button>
            <div className="menu" role="menu">
              <a className="opt" role="menuitem" href="/profile/"><Icon name="gear" />Профиль и пароль</a>
              {me.features.legacy_site && (
                <a className="opt" role="menuitem" href="/"><Icon name="old" />Прежний интерфейс сайта</a>
              )}
              <hr />
              <form method="post" action="/logout/">
                <input type="hidden" name="csrfmiddlewaretoken" value={csrfToken()} />
                <button className="opt" role="menuitem" type="submit" style={{ width: "100%", border: 0, background: "none" }}>
                  <Icon name="out" />Выйти
                </button>
              </form>
            </div>
          </div>
        </div>
        <nav aria-label="Разделы">
          {me.features.coach_only ? (
            <NavLink to="/" end className={({ isActive }) => (isActive ? "on" : "")}><Icon name="ski" />Тренировки</NavLink>
          ) : (
            <>
            <NavLink to="/" end className={({ isActive }) => (isActive ? "on" : "")}><Icon name="users" />Состав</NavLink>
            <NavLink to="/files" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="inbox" />Файлы без спортсмена</NavLink>
            <NavLink to="/former" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="clock" />Бывшие</NavLink>
            {me.features.roster_transfer && (
              <NavLink to="/transfer" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="swap" />Перенос состава</NavLink>
            )}
            <NavLink to="/review" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="check" />Проверка загрузок</NavLink>
            <NavLink to="/access" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="key" />Доступ</NavLink>
            <NavLink to="/exports" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="dl" />Выгрузки</NavLink>
              {me.features.coach_view && (
                <NavLink to="/coach" className={({ isActive }) => (isActive ? "on" : "")}><Icon name="ski" />Тренер</NavLink>
              )}
            </>
          )}
        </nav>
      </header>
      <main>
        {value.readOnly && <div className="banner">Сезон {seasons(me, season)} — только просмотр</div>}
        {me.features.coach_only ? (
          <Routes>
            <Route path="*" element={<CoachPage />} />
          </Routes>
        ) : (
        <Routes>
          <Route path="/" element={<RosterPage />} />
          <Route path="/athletes/:id" element={<RosterPage />} />
          <Route path="/files" element={<FilesPage />} />
          <Route path="/former" element={<FormerRoute />} />
          <Route path="/former/athletes/:id" element={<FormerRoute />} />
          <Route path="/transfer" element={<TransferPage />} />
          <Route path="/exports" element={<ExportsPage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/access" element={<AccessPage />} />
          {me.features.coach_view && <Route path="/coach" element={<CoachPage />} />}
          <Route path="*" element={<RosterPage />} />
        </Routes>
        )}
      </main>
      {toastState && (
        <div className="toast" role="status">
          {toastState.text}
          {toastState.undo && (
            <button
              type="button"
              onClick={() => {
                toastState.undo?.();
                setToastState(null);
              }}
            >
              Отменить
            </button>
          )}
        </div>
      )}
    </Ctx.Provider>
  );
}

function FormerRoute() {
  const navigate = useNavigate();
  const { id } = useParams();
  return (
    <>
      <FormerPage onOpen={(athleteId) => navigate(`/former/athletes/${athleteId}`)} />
      {id && <AthleteDrawer key={id} athleteId={Number(id)} onClose={() => navigate("/former")} />}
    </>
  );
}

function seasons(me: Me, value: string) {
  return me.seasons.find((s) => s.value === value)?.label ?? value;
}

