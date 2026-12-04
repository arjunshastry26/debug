import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "@/components/Layout";
import { TraceExplorerPage } from "@/pages/TraceExplorerPage";
import { TraceDebuggerPage } from "@/pages/TraceDebuggerPage";
import { RagInspectorPage } from "@/pages/RagInspectorPage";
import { IntegrationGuidePage } from "@/pages/IntegrationGuidePage";

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/traces" replace />} />
        <Route path="/traces" element={<TraceExplorerPage />} />
        <Route path="/trace/:traceId" element={<TraceDebuggerPage />} />
        <Route path="/rag" element={<RagInspectorPage />} />
        <Route path="/rag/:traceId" element={<RagInspectorPage />} />
        <Route path="/guide" element={<IntegrationGuidePage />} />
        <Route path="*" element={<Navigate to="/traces" replace />} />
      </Route>
    </Routes>
  );
}
