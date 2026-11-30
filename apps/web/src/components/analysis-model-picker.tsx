"use client";

import { useI18n } from "./locale-provider";
import { useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { api, type QuestionModels } from "@/lib/api";

export function useAnalysisModel() {
  const catalog = useQuery({
    queryKey: ["question-models"],
    queryFn: () => api<QuestionModels>("/models"),
    staleTime: 60_000,
  });
  const [selected, setModel] = useState("");
  const model = catalog.data?.models.some((item) => item.id === selected)
    ? selected
    : catalog.data?.default_model || "";
  return { catalog, model, setModel, ready: !!catalog.data };
}

export default function AnalysisModelPicker({
  selection,
  disabled = false,
  label = "分析模型",
}: {
  selection: ReturnType<typeof useAnalysisModel>;
  disabled?: boolean;
  label?: string;
}) {
  const { t } = useI18n();
  const id = useId();
  const { catalog, model, setModel } = selection;
  return (
    <div className="analysis-model-field">
      <label htmlFor={id}>{t(label)}</label>
      <div className="analysis-model-input">
        <select
          id={id}
          value={model}
          disabled={disabled || !catalog.data?.models.length}
          onChange={(e) => setModel(e.target.value)}
        >
          {!catalog.data?.models.length && (
            <option value="">
              {catalog.isPending
                ? t("加载模型…")
                : catalog.error
                  ? t("模型列表加载失败")
                  : t("仅结构分析（未配置模型）")}
            </option>
          )}
          {catalog.data?.models.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}
              {item.id === catalog.data.default_model ? t(" · 默认") : ""}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="model-refresh"
          aria-label={t("刷新分析模型列表")}
          disabled={disabled || catalog.isFetching}
          onClick={() => void catalog.refetch()}
        >
          <RefreshCw size={15} />
        </button>
      </div>
      <small>
        {catalog.data?.provider === "none"
          ? t("仅解析代码结构，尚未配置生成模型。")
          : t("用于本次架构、Wiki 和流程生成；重试沿用此模型。")}
      </small>
      {catalog.error && (
        <p className="form-error" role="alert">
          {catalog.error.message}
          {t("，请刷新模型列表。")}
        </p>
      )}
    </div>
  );
}
