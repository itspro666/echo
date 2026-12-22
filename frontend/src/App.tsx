import { useEffect } from "react";
import { Navigate, Route, Routes } from "react-router-dom";

import Layout from "./components/Layout";
import Chat from "./pages/Chat";
import Goals from "./pages/Goals";
import Graph from "./pages/Graph";
import Login from "./pages/Login";
import MemoryCenter from "./pages/MemoryCenter";
import Mood from "./pages/Mood";
import Settings from "./pages/Settings";
import { useAuth } from "./store/auth";

export default function App() {
  const { user, loadUser } = useAuth();

  useEffect(() => {
    void loadUser();
  }, [loadUser]);

  return (
    <Routes>
      <Route path="/login" element={user ? <Navigate to="/" replace /> : <Login />} />
      <Route
        path="/"
        element={user ? <Layout /> : <Navigate to="/login" replace />}
      >
        <Route index element={<Chat />} />
        <Route path="memories" element={<MemoryCenter />} />
        <Route path="goals" element={<Goals />} />
        <Route path="mood" element={<Mood />} />
        <Route path="graph" element={<Graph />} />
        <Route path="settings" element={<Settings />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
