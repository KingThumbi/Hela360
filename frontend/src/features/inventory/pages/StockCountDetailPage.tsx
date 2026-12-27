import { buttonVariants } from "@/components/ui/buttonVariants";
import {
  ArrowLeft,
  CheckCircle2,
  ClipboardList,
  FileClock,
  Plus,
  RefreshCw,
  Search,
  ShieldX,
  XCircle,
} from "lucide-react";
import {
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Link,
  useNavigate,
  useParams,
} from "react-router-dom";
import { toast } from "sonner";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  AddDiscoveredStockDialog,
} from "@/features/inventory/components/AddDiscoveredStockDialog";
import {
  RecordSelectedStockProductDialog,
} from "@/features/inventory/components/RecordSelectedStockProductDialog";
import {
  StockCountUnitSelector,
} from "@/features/inventory/components/StockCountUnitSelector";
import {
  StockCountExportActions,
} from "@/features/inventory/components/StockCountExportActions";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Page,
  PageActions,
  PageContent,
  PageDescription,
  PageHeader,
  PageSection,
  PageTitle,
  PageToolbar,
} from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  useCancelStockCount,
  useCompleteStockCount,
  useConfirmStockCountNoStock,
  useCreateStockAdjustmentFromCount,
  useStockCount,
  useSupersedeStockCount,
  useUpdateStockCountItem,
} from "@/hooks/queries/inventory";
import {
  useAuthorization,
} from "@/hooks/useAuthorization";
import { createClientId } from "@/lib/clientId";
import { PATHS } from "@/routes/routes";
import type {
  StockCount,
  StockCountItem,
  StockCountProduct,
  StockCountScopeProduct,
} from "@/types/entities";

type ItemFilter =
  | "all"
  | "counted"
  | "uncounted"
  | "variance"
  | "shortage"
  | "overage"
  | "matched"
  | "expired";

const ITEM_FILTERS: Array<{
  value: ItemFilter;
  label: string;
}> = [
  {
    value: "all",
    label: "All",
  },
  {
    value: "counted",
    label: "Counted",
  },
  {
    value: "uncounted",
    label: "Uncounted",
  },
  {
    value: "variance",
    label: "Variance only",
  },
  {
    value: "expired",
    label: "Expired",
  },
];

function dateTimeLabel(value: string | null): string {
  if (!value) {
    return "Unknown";
  }

  return new Date(value).toLocaleString();
}

function dateLabel(value: string | null): string {
  if (!value) {
    return "None";
  }

  return new Date(`${value}T00:00:00`).toLocaleDateString();
}

function stockCountItemIsExpired(
  item: StockCountItem,
): boolean {
  if (item.batch?.is_expired) {
    return true;
  }

  const observedExpiry =
    item.observed_expiry_date;

  if (!observedExpiry) {
    return false;
  }

  const expiry = new Date(
    `${observedExpiry}T23:59:59`,
  );

  if (Number.isNaN(expiry.getTime())) {
    return false;
  }

  return expiry.getTime() < Date.now();
}

function quantity(value: string | null | undefined): string {
  if (value == null) {
    return "Not counted";
  }
  const normalized = Number(value);
  return Number.isFinite(normalized)
    ? normalized.toLocaleString(undefined, {
        maximumFractionDigits: 4,
      })
    : value;
}

function trimDecimalZeros(value: string): string {
  if (!value.includes(".")) {
    return value;
  }
  return value.replace(/\.?0+$/, "");
}

function decimalParts(value: string): {
  sign: -1 | 0 | 1;
  normalized: string;
} {
  const trimmed = value.trim();
  const sign = trimmed.startsWith("-") ? -1 : 1;
  const unsigned = trimmed.replace(/^[+-]/, "");
  const [
    wholeRaw,
    fractionalRaw = "",
  ] = unsigned.split(".");
  const whole = wholeRaw.replace(/^0+(?=\d)/, "") || "0";
  const fractional = fractionalRaw.replace(/0+$/, "");
  const normalized = fractional
    ? `${whole}.${fractional}`
    : whole;

  if (/^0(?:\.0*)?$/.test(normalized)) {
    return {
      sign: 0,
      normalized: "0",
    };
  }

  return {
    sign,
    normalized: trimDecimalZeros(normalized),
  };
}

const REVIEW_FILTERS: Array<{
  value: ItemFilter;
  label: string;
}> = [
  {
    value: "all",
    label: "All",
  },
  {
    value: "shortage",
    label: "Shortages",
  },
  {
    value: "overage",
    label: "Overages",
  },
  {
    value: "matched",
    label: "Matched",
  },
  {
    value: "expired",
    label: "Expired",
  },
];

type ItemSort =
  | "line"
  | "absolute_variance"
  | "shortage"
  | "overage";

const ITEM_SORT_OPTIONS: Array<{
  value: ItemSort;
  label: string;
}> = [
  {
    value: "absolute_variance",
    label: "Largest discrepancy",
  },
  {
    value: "shortage",
    label: "Largest shortage",
  },
  {
    value: "overage",
    label: "Largest overage",
  },
  {
    value: "line",
    label: "Count line",
  },
];

function numericQuantity(
  value: string | null | undefined,
): number {
  if (
    value === null ||
    value === undefined ||
    value === ""
  ) {
    return 0;
  }

  const parsed = Number(value);

  return Number.isFinite(parsed)
    ? parsed
    : 0;
}

function stockCountReviewCounts(
  count: StockCount,
) {
  let matchedItems = 0;
  let expiredVarianceItems = 0;

  for (const item of count.items) {
    if (item.counted_quantity === null) {
      continue;
    }

    const variance = numericQuantity(
      item.variance_quantity,
    );

    if (variance === 0) {
      matchedItems += 1;
    }

    if (
      stockCountItemIsExpired(item) &&
      variance !== 0
    ) {
      expiredVarianceItems += 1;
    }
  }

  return {
    matchedItems,
    expiredVarianceItems,
  };
}


function varianceState(
  value: string | null | undefined,
): "uncounted" | "matched" | "over" | "short" {
  if (value == null) {
    return "uncounted";
  }
  const parsed = decimalParts(value);
  if (parsed.sign === 0) {
    return "matched";
  }
  return parsed.sign > 0 ? "over" : "short";
}

function varianceLabel(value: string | null | undefined): string {
  const state = varianceState(value);
  if (state === "uncounted") {
    return "Not counted";
  }
  if (state === "matched") {
    return "0 · Matched";
  }
  const parsed = decimalParts(value ?? "0");
  return `${parsed.sign > 0 ? "+" : "-"}${quantity(parsed.normalized)} · ${
    state === "over" ? "Over" : "Short"
  }`;
}

function varianceBadgeVariant(
  value: string | null | undefined,
): "default" | "outline" | "secondary" {
  const state = varianceState(value);
  if (state === "matched") {
    return "secondary";
  }
  if (state === "uncounted") {
    return "outline";
  }
  return "default";
}

function stockCountLinkStatusLabel(
  status: string,
): string {
  if (status === "open") {
    return "Counting";
  }

  if (status === "completed") {
    return "Completed";
  }

  if (status === "cancelled") {
    return "Cancelled";
  }

  if (status === "superseded") {
    return "Superseded";
  }

  return status;
}

function stockCountLifecycleLabel(
  count: StockCount,
): string {
  if (count.status === "open") {
    return "Counting";
  }

  if (count.status === "cancelled") {
    return "Cancelled";
  }

  if (count.status === "superseded") {
    return "Superseded";
  }

  if (count.status === "completed" && count.adjustment) {
    return "Posted";
  }

  if (
    count.status === "completed" &&
    (count.summary.variance_items ?? 0) > 0
  ) {
    return "Awaiting Posting";
  }

  if (count.status === "completed") {
    return "Completed";
  }

  return count.status;
}

function stockCountLifecycleBadgeClass(
  count: StockCount,
): string {
  if (count.status === "open") {
    return (
      "border-blue-200 bg-blue-50 text-blue-700 " +
      "dark:border-blue-900/60 dark:bg-blue-950/40 " +
      "dark:text-blue-300"
    );
  }

  if (count.status === "cancelled") {
    return (
      "border-slate-200 bg-slate-50 text-slate-600 " +
      "dark:border-slate-800 dark:bg-slate-900/50 " +
      "dark:text-slate-300"
    );
  }

  if (count.status === "superseded") {
    return (
      "border-violet-200 bg-violet-50 text-violet-700 " +
      "dark:border-violet-900/60 dark:bg-violet-950/30 " +
      "dark:text-violet-300"
    );
  }

  if (count.status === "completed" && count.adjustment) {
    return (
      "border-emerald-200 bg-emerald-50 text-emerald-700 " +
      "dark:border-emerald-900/60 dark:bg-emerald-950/40 " +
      "dark:text-emerald-300"
    );
  }

  if (
    count.status === "completed" &&
    (count.summary.variance_items ?? 0) > 0
  ) {
    return (
      "border-amber-200 bg-amber-50 text-amber-800 " +
      "dark:border-amber-900/60 dark:bg-amber-950/40 " +
      "dark:text-amber-300"
    );
  }

  return (
    "border-emerald-200 bg-emerald-50 text-emerald-700 " +
    "dark:border-emerald-900/60 dark:bg-emerald-950/40 " +
    "dark:text-emerald-300"
  );
}

function decimalInputIsValid(value: string): boolean {
  return /^\d+(?:\.\d+)?$/.test(value.trim());
}

function errorMessage(error: unknown): string {
  return error instanceof Error
    ? error.message
    : "Something went wrong.";
}

function createAdjustmentIdempotencyKey(): string {
  return `stock-count-adjustment-${createClientId()}`;
}

export function StockCountDetailPage() {
  const navigate = useNavigate();
  const {
    countId,
  } = useParams();
  const stockCountQuery = useStockCount(countId);
  const completeStockCount = useCompleteStockCount();
  const cancelStockCount = useCancelStockCount();
  const supersedeStockCount = useSupersedeStockCount();
  const createAdjustmentFromCount = useCreateStockAdjustmentFromCount();
  const authorization = useAuthorization();
  const [
    completeOpen,
    setCompleteOpen,
  ] = useState(false);
  const [
    cancelOpen,
    setCancelOpen,
  ] = useState(false);
  const [
    adjustmentOpen,
    setAdjustmentOpen,
  ] = useState(false);
  const [
    supersedeOpen,
    setSupersedeOpen,
  ] = useState(false);
  const [
    supersedeReason,
    setSupersedeReason,
  ] = useState("");
  const [
    discoveredOpen,
    setDiscoveredOpen,
  ] = useState(false);
  const [
    selectedScopeProduct,
    setSelectedScopeProduct,
  ] = useState<StockCountProduct | null>(null);
  const [
    adjustmentIdempotencyKey,
    setAdjustmentIdempotencyKey,
  ] = useState(createAdjustmentIdempotencyKey);

  const count = stockCountQuery.data;

  const unresolvedScopeProductCount =
    count?.scope_type === "selected"
      ? count.scope_products.filter(
          (scopeProduct) =>
            scopeProduct.resolution_status === "unresolved",
        ).length
      : 0;

  const isReadyToComplete =
    Boolean(count) &&
    count?.summary.uncounted_items === 0 &&
    unresolvedScopeProductCount === 0;

  const canAdjustStock = authorization.can("inventory.adjust");
  const canPostAdjustment =
    Boolean(count) &&
    count?.status === "completed" &&
    canAdjustStock &&
    (count.summary.variance_items ?? 0) > 0 &&
    !count.adjustment;

  const canSupersede =
    Boolean(count) &&
    count?.status === "completed" &&
    canAdjustStock &&
    !count.adjustment;

  const completeCount = () => {
    if (!count) {
      return;
    }
    completeStockCount.mutate(count.id, {
      onSuccess: () => {
        toast.success("Stock Count completed.");
        setCompleteOpen(false);
        stockCountQuery.refetch();
      },
      onError: (error) => {
        toast.error(errorMessage(error));
        stockCountQuery.refetch();
      },
    });
  };

  const cancelCount = () => {
    if (!count) {
      return;
    }
    cancelStockCount.mutate(count.id, {
      onSuccess: () => {
        toast.success("Stock Count cancelled.");
        setCancelOpen(false);
        stockCountQuery.refetch();
      },
      onError: (error) => {
        toast.error(errorMessage(error));
        stockCountQuery.refetch();
      },
    });
  };

  const supersedeCount = () => {
    if (!count) {
      return;
    }

    const reason =
      supersedeReason.trim();

    if (!reason) {
      toast.error(
        "A reason is required to supersede this Stock Count.",
      );
      return;
    }

    supersedeStockCount.mutate(
      {
        countId: count.id,
        reason,
      },
      {
        onSuccess: () => {
          toast.success(
            "Stock Count marked as superseded.",
          );
          setSupersedeOpen(false);
          setSupersedeReason("");
          stockCountQuery.refetch();
        },
        onError: (error) => {
          toast.error(
            errorMessage(error),
          );
          stockCountQuery.refetch();
        },
      },
    );
  };

  const postAdjustment = () => {
    if (!count) {
      return;
    }

    createAdjustmentFromCount.mutate(
      {
        countId: count.id,
        payload: {
          idempotency_key: adjustmentIdempotencyKey,
          reason_code: "stock_count",
        },
      },
      {
        onSuccess: (adjustment) => {
          toast.success("Stock Adjustment posted.");
          setAdjustmentOpen(false);
          setAdjustmentIdempotencyKey(createAdjustmentIdempotencyKey());
          stockCountQuery.refetch();
          navigate(PATHS.INVENTORY.stockAdjustment(adjustment.id));
        },
        onError: (error) => {
          toast.error(errorMessage(error));
          stockCountQuery.refetch();
        },
      },
    );
  };

  return (
    <Page>
      <PageHeader>
        <div>
          <PageTitle>Stock Count</PageTitle>
          <PageDescription>
            Record and review physical stock observations.
          </PageDescription>
        </div>

        <PageActions>
          <Link
            to={PATHS.INVENTORY.STOCK_COUNTS}
            className={buttonVariants({
              variant: "outline",
            })}
          >
            <ArrowLeft />
            Stock Counts
          </Link>
          <Button
            type="button"
            variant="outline"
            onClick={() => stockCountQuery.refetch()}
            disabled={stockCountQuery.isFetching}
          >
            <RefreshCw
              className={stockCountQuery.isFetching ? "animate-spin" : undefined}
            />
            Refresh
          </Button>

          {count ? (
            <StockCountExportActions
              count={count}
            />
          ) : null}
          {count?.status === "open" ? (
            <>
              <Button
                type="button"
                variant="outline"
                onClick={() => setDiscoveredOpen(true)}
              >
                <Plus />
                Record Discovered Stock
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => setCancelOpen(true)}
                disabled={cancelStockCount.isPending}
              >
                <XCircle />
                Cancel
              </Button>
              <Button
                type="button"
                onClick={() => setCompleteOpen(true)}
                disabled={
                  completeStockCount.isPending ||
                  !isReadyToComplete
                }
              >
                <CheckCircle2 />
                Complete
              </Button>
            </>
          ) : null}
          {canSupersede ? (
            <Button
              type="button"
              variant="outline"
              onClick={() =>
                setSupersedeOpen(true)
              }
              disabled={
                supersedeStockCount.isPending
              }
            >
              <ShieldX />
              Mark Superseded
            </Button>
          ) : null}

          {canPostAdjustment ? (
            <Button
              type="button"
              onClick={() => setAdjustmentOpen(true)}
              disabled={createAdjustmentFromCount.isPending}
            >
              <FileClock />
              Post Stock Adjustment
            </Button>
          ) : null}
          {count?.adjustment && canAdjustStock ? (
            <Link
              to={PATHS.INVENTORY.stockAdjustment(count.adjustment.id)}
              className={buttonVariants({
                variant: "outline",
              })}
            >
              <FileClock />
              View Adjustment
            </Link>
          ) : null}
        </PageActions>
      </PageHeader>

      <PageContent>
        {!countId ? (
          <PageSection>
            <EmptyState
              title="Stock Count not selected"
              description="Open a Stock Count to review physical observations."
            />
          </PageSection>
        ) : stockCountQuery.isLoading ? (
          <PageSection>
            <LoadingState title="Loading Stock Count" />
          </PageSection>
        ) : stockCountQuery.isError ? (
          <PageSection>
            <ErrorState
              title="Stock Count unavailable"
              description={errorMessage(stockCountQuery.error)}
            />
          </PageSection>
        ) : count ? (
          <StockCountDetail
            count={count}
            onLineUpdated={() => stockCountQuery.refetch()}
            onScopeUpdated={() => stockCountQuery.refetch()}
            onRecordPhysicalStock={(product) => {
              setSelectedScopeProduct(product);
            }}
            canAdjustStock={canAdjustStock}
          />
        ) : null}
      </PageContent>

      {count?.status === "open" && selectedScopeProduct ? (
        <RecordSelectedStockProductDialog
          key={selectedScopeProduct.id}
          countId={count.id}
          product={selectedScopeProduct}
          open={Boolean(selectedScopeProduct)}
          onOpenChange={(open) => {
            if (!open) {
              setSelectedScopeProduct(null);
            }
          }}
          onCreated={() => {
            setSelectedScopeProduct(null);
            stockCountQuery.refetch();
          }}
        />
      ) : null}

      {count?.status === "open" ? (
        <AddDiscoveredStockDialog
          countId={count.id}
          scopeType={count.scope_type}
          scopeProducts={count.scope_products}
          open={discoveredOpen}
          onOpenChange={setDiscoveredOpen}
          onCreated={() => {
            stockCountQuery.refetch();
          }}
        />
      ) : null}

      <AlertDialog
        open={completeOpen}
        onOpenChange={setCompleteOpen}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Complete Stock Count</AlertDialogTitle>
            <AlertDialogDescription>
              Completing this count records the final physical observations and variances. It does not adjust inventory quantities.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={completeStockCount.isPending}>
              Keep Open
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={completeCount}
              disabled={completeStockCount.isPending}
            >
              Complete Count
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog
        open={cancelOpen}
        onOpenChange={setCancelOpen}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Cancel Stock Count</AlertDialogTitle>
            <AlertDialogDescription>
              Cancelling ends this count without changing inventory.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={cancelStockCount.isPending}>
              Keep Counting
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={cancelCount}
              disabled={cancelStockCount.isPending}
            >
              Cancel Count
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog
        open={supersedeOpen}
        onOpenChange={(open) => {
          setSupersedeOpen(open);

          if (!open) {
            setSupersedeReason("");
          }
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Mark Stock Count Superseded
            </AlertDialogTitle>
            <AlertDialogDescription>
              This closes the completed Stock Count
              without posting its variances. The count
              remains preserved as historical evidence
              and cannot later be posted.
            </AlertDialogDescription>
          </AlertDialogHeader>

          <div className="space-y-2">
            <Label
              htmlFor="supersede-stock-count-reason"
            >
              Reason
            </Label>

            <Input
              id="supersede-stock-count-reason"
              value={supersedeReason}
              onChange={(event) =>
                setSupersedeReason(
                  event.target.value,
                )
              }
              maxLength={1000}
              placeholder={
                "e.g. Superseded by subsequent recounts and inventory movements"
              }
            />

            <p className="text-xs text-muted-foreground">
              A reason is required and will
              become part of the Stock Count
              audit trail.
            </p>
          </div>

          <AlertDialogFooter>
            <AlertDialogCancel
              disabled={
                supersedeStockCount.isPending
              }
            >
              Keep Awaiting Posting
            </AlertDialogCancel>

            <AlertDialogAction
              onClick={supersedeCount}
              disabled={
                supersedeStockCount.isPending ||
                !supersedeReason.trim()
              }
            >
              Mark Superseded
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog
        open={adjustmentOpen}
        onOpenChange={setAdjustmentOpen}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Post Variance Adjustment</AlertDialogTitle>
            <AlertDialogDescription>
              This will create a separate Stock Adjustment using the final recorded Stock Count variances and will change inventory quantities. The Stock Count itself will remain unchanged.
            </AlertDialogDescription>
          </AlertDialogHeader>
          {count ? (() => {
            const reviewCounts =
              stockCountReviewCounts(count);

            return (
              <div className="space-y-3">
                <div className="rounded-md border bg-muted/20 p-3 text-sm">
                  <div className="font-medium">
                    {count.count_number}
                  </div>
                  <div className="text-muted-foreground">
                    {count.warehouse.code} -{" "}
                    {count.warehouse.name}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2 text-sm">
                  <div className="rounded-md border p-3">
                    <div className="text-xs uppercase text-muted-foreground">
                      Variance Lines
                    </div>
                    <div className="mt-1 font-medium">
                      {count.summary.variance_items ?? 0}
                    </div>
                  </div>

                  <div className="rounded-md border p-3">
                    <div className="text-xs uppercase text-muted-foreground">
                      Shortage Lines
                    </div>
                    <div className="mt-1 font-medium">
                      {count.summary.negative_variance_items ?? 0}
                    </div>
                  </div>

                  <div className="rounded-md border p-3">
                    <div className="text-xs uppercase text-muted-foreground">
                      Overage Lines
                    </div>
                    <div className="mt-1 font-medium">
                      {count.summary.positive_variance_items ?? 0}
                    </div>
                  </div>

                  <div className="rounded-md border p-3">
                    <div className="text-xs uppercase text-muted-foreground">
                      Matched Lines
                    </div>
                    <div className="mt-1 font-medium">
                      {reviewCounts.matchedItems}
                    </div>
                  </div>
                </div>

                <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
                  Posting will apply these final variances to inventory.
                  The completed Stock Count remains preserved as the
                  source evidence and cannot be edited by this action.
                </div>
              </div>
            );
          })() : null}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={createAdjustmentFromCount.isPending}>
              Review Count
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={postAdjustment}
              disabled={createAdjustmentFromCount.isPending}
            >
              Post Adjustment
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Page>
  );
}

function StockCountDetail({
  count,
  onLineUpdated,
  onScopeUpdated,
  onRecordPhysicalStock,
  canAdjustStock,
}: {
  count: StockCount;
  onLineUpdated: () => void;
  onScopeUpdated: () => void;
  onRecordPhysicalStock: (
    product: StockCountProduct,
  ) => void;
  canAdjustStock: boolean;
}) {
  const isOpen = count.status === "open";

  const exposesSystemQuantities =
    count.status !== "open" ||
    count.count_mode === "visible";

  const progressPercentage =
    count.summary.total_items > 0
      ? Math.round(
          (count.summary.counted_items /
            count.summary.total_items) *
            100,
        )
      : 100;

  const unresolvedScopeProducts =
    count.scope_type === "selected"
      ? count.scope_products.filter(
          (scopeProduct) =>
            scopeProduct.resolution_status === "unresolved",
        )
      : [];

  const isReadyToComplete =
    count.summary.uncounted_items === 0 &&
    unresolvedScopeProducts.length === 0;

  return (
    <>
      <PageSection>
        <div className="grid gap-4 lg:grid-cols-4">
          <DetailBlock
            label="Count #"
            value={count.count_number}
          />
          <DetailBlock
            label="Warehouse"
            value={`${count.warehouse.code} - ${count.warehouse.name}`}
          />
          <DetailBlock
            label="Status"
            value={<Badge
              variant="outline"
              className={stockCountLifecycleBadgeClass(count)}
            >
              {stockCountLifecycleLabel(count)}
            </Badge>}
          />
          <DetailBlock
            label="Scope"
            value={count.scope_type === "selected" ? "Selected Products" : "Full Warehouse"}
          />
          <DetailBlock
            label="Count Mode"
            value={
              count.count_mode === "blind"
                ? "Blind Count"
                : "Visible Count"
            }
          />
          <DetailBlock
            label="Snapshot"
            value={dateTimeLabel(count.snapshot_at)}
          />
          <DetailBlock
            label="Started"
            value={dateTimeLabel(count.started_at)}
          />
          <DetailBlock
            label="Started By"
            value={count.started_by?.name ?? count.started_by?.username ?? "Unknown"}
          />
          <DetailBlock
            label="Progress"
            value={`${count.summary.counted_items} of ${count.summary.total_items}`}
          />
          {count.completed_at ? (
            <>
              <DetailBlock
                label="Completed"
                value={dateTimeLabel(count.completed_at)}
              />
              <DetailBlock
                label="Completed By"
                value={count.completed_by?.name ?? count.completed_by?.username ?? "Unknown"}
              />
            </>
          ) : null}
          {count.cancelled_at ? (
            <>
              <DetailBlock
                label="Cancelled"
                value={dateTimeLabel(count.cancelled_at)}
              />
              <DetailBlock
                label="Cancelled By"
                value={count.cancelled_by?.name ?? count.cancelled_by?.username ?? "Unknown"}
              />
            </>
          ) : null}
          {count.recount_of ? (
            <DetailBlock
              label="Recount Of"
              value={
                <Link
                  to={
                    PATHS.INVENTORY.stockCount(
                      count.recount_of.id,
                    )
                  }
                  className={
                    "inline-flex items-center gap-2 " +
                    "font-medium text-primary underline-offset-4 " +
                    "hover:underline"
                  }
                >
                  {count.recount_of.count_number}

                  <Badge variant="outline">
                    {stockCountLinkStatusLabel(
                      count.recount_of.status,
                    )}
                  </Badge>
                </Link>
              }
            />
          ) : null}

          {count.superseded_at ? (
            <>
              <DetailBlock
                label="Superseded"
                value={dateTimeLabel(
                  count.superseded_at,
                )}
              />
              <DetailBlock
                label="Superseded By"
                value={
                  count.superseded_by?.name ??
                  count.superseded_by?.username ??
                  "Unknown"
                }
              />
              <DetailBlock
                label="Supersede Reason"
                value={
                  count.superseded_reason ??
                  "No reason recorded"
                }
              />
            </>
          ) : null}
          {count.recounts.length > 0 ? (
            <DetailBlock
              label="Recounts"
              value={
                <div
                  className={
                    "flex flex-wrap items-center gap-2"
                  }
                >
                  {count.recounts.map(
                    (recount) => (
                      <Link
                        key={recount.id}
                        to={
                          PATHS.INVENTORY.stockCount(
                            recount.id,
                          )
                        }
                        className={
                          "inline-flex items-center gap-2 " +
                          "rounded-md border px-2 py-1 " +
                          "font-medium hover:bg-muted/50"
                        }
                      >
                        <span>
                          {recount.count_number}
                        </span>

                        <Badge
                          variant="outline"
                          className="text-[10px]"
                        >
                          {stockCountLinkStatusLabel(
                            recount.status,
                          )}
                        </Badge>
                      </Link>
                    ),
                  )}
                </div>
              }
            />
          ) : null}

          <DetailBlock
            label="Notes"
            value={count.notes ?? "None"}
          />
        </div>
      </PageSection>

      <PageSection>
        <div
          className={
            exposesSystemQuantities
              ? "grid gap-3 md:grid-cols-3"
              : "grid gap-3 md:grid-cols-2"
          }
        >
          <SummaryBlock
            label="Counted"
            value={`${count.summary.counted_items} / ${count.summary.total_items}`}
            detail={`${progressPercentage}% complete`}
          />

          {exposesSystemQuantities ? (
            <SummaryBlock
              label="Variance Lines"
              value={`${count.summary.variance_items ?? 0}`}
              detail={`${count.summary.positive_variance_items ?? 0} over · ${count.summary.negative_variance_items ?? 0} short`}
            />
          ) : null}

          <SummaryBlock
            label="Readiness"
            value={
              count.status === "open"
                ? isReadyToComplete
                  ? "Ready to complete"
                  : "Needs attention"
                : count.status === "superseded"
                  ? "Superseded"
                  : count.status === "completed" &&
                    count.adjustment
                  ? "Posted"
                  : count.status === "completed" &&
                      (count.summary.variance_items ?? 0) > 0
                    ? "Awaiting posting"
                    : count.status === "completed"
                      ? "Complete"
                      : "Not active"
            }
            detail={
              count.status === "open"
                ? count.count_mode === "blind"
                  ? isReadyToComplete
                    ? "All required physical observations are recorded. System quantities and differences remain hidden until this blind count is completed."
                    : "Finish the required physical observations before completing this blind count."
                  : isReadyToComplete
                    ? "All required physical observations are recorded and the count can now be completed."
                    : "Finish the required physical observations before completing this count."
                : count.status === "superseded"
                  ? (
                      count.superseded_reason
                        ? `Closed without posting: ${count.superseded_reason}`
                        : "This Stock Count was closed without posting."
                    )
                  : count.status === "completed" &&
                    count.adjustment
                  ? `Inventory changes were applied through Stock Adjustment ${count.adjustment.adjustment_number}.`
                  : count.status === "completed" &&
                      (count.summary.variance_items ?? 0) > 0
                    ? "Review the final variances before posting the Stock Adjustment. Inventory has not changed yet."
                    : count.status === "completed"
                      ? "The Stock Count is complete and no Stock Adjustment is required."
                      : "This Stock Count is no longer active."
            }
          />
        </div>

        <div className="mt-3 h-2 overflow-hidden rounded-full bg-muted">
          <div
            className="h-full bg-foreground transition-[width]"
            style={{
              width: `${progressPercentage}%`,
            }}
          />
        </div>
      </PageSection>

      <PageSection>
        <div className="rounded-md border bg-muted/20 p-4 text-sm text-muted-foreground">
          {count.status === "open" && count.count_mode === "blind"
            ? "Blind count is active. Record the physical quantities observed without reference to system stock. System quantities and variances will be revealed when the count is completed."
            : "Expected Qty accounts for stock movements after the count snapshot. Snapshot Qty, Expected Qty, and Variance are read-only server values."}
        </div>
      </PageSection>

      {count.status === "superseded" ? (
        <PageSection>
          <div className="rounded-md border border-violet-200 bg-violet-50 p-4 text-sm text-violet-900 dark:border-violet-900/60 dark:bg-violet-950/30 dark:text-violet-200">
            This Stock Count is preserved as historical evidence
            and was closed without posting a Stock Adjustment.
            {count.superseded_reason
              ? ` Reason: ${count.superseded_reason}`
              : ""}
          </div>
        </PageSection>
      ) : null}

      {count.status === "completed" ? (
        <PageSection>
          <div className="rounded-md border bg-muted/20 p-4 text-sm text-muted-foreground">
            {count.adjustment ? (
              <>
                Adjustment posted:{" "}
                {canAdjustStock ? (
                  <Link
                    to={PATHS.INVENTORY.stockAdjustment(count.adjustment.id)}
                    className="font-medium underline"
                  >
                    {count.adjustment.adjustment_number}
                  </Link>
                ) : (
                  count.adjustment.adjustment_number
                )}
              </>
            ) : count.summary.variance_items === 0 ? (
              "No stock adjustment required."
            ) : (
              "Final variances can be posted as a separate Stock Adjustment. The recorded count observations remain unchanged."
            )}
          </div>
        </PageSection>
      ) : null}

      {count.scope_type === "selected" ? (
        <PageSection>
          <SelectedStockCountScope
            count={count}
            onScopeUpdated={onScopeUpdated}
            onRecordPhysicalStock={onRecordPhysicalStock}
          />
        </PageSection>
      ) : null}

      <PageSection>
        <StockCountItemsTable
          key={count.id}
          count={count}
          isOpen={isOpen}
          onLineUpdated={onLineUpdated}
        />
      </PageSection>
    </>
  );
}

function SelectedStockCountScope({
  count,
  onScopeUpdated,
  onRecordPhysicalStock,
}: {
  count: StockCount;
  onScopeUpdated: () => void;
  onRecordPhysicalStock: (
    product: StockCountProduct,
  ) => void;
}) {
  const confirmNoStock =
    useConfirmStockCountNoStock();

  const [
    confirmationTarget,
    setConfirmationTarget,
  ] = useState<StockCountScopeProduct | null>(
    null,
  );

  const confirm = () => {
    if (!confirmationTarget) {
      return;
    }

    confirmNoStock.mutate(
      {
        countId: count.id,
        productId:
          confirmationTarget.product.id,
      },
      {
        onSuccess: () => {
          toast.success(
            "No stock found confirmed.",
          );
          setConfirmationTarget(null);
          onScopeUpdated();
        },

        onError: (error) => {
          toast.error(
            errorMessage(error),
          );
          onScopeUpdated();
        },
      },
    );
  };

  const statusLabel = (
    scopeProduct: StockCountScopeProduct,
  ): string => {
    if (
      scopeProduct.resolution_status ===
      "no_stock_confirmed"
    ) {
      return "No stock found";
    }

    if (
      scopeProduct.resolution_status ===
      "physical_lines"
    ) {
      return "Physical stock recorded";
    }

    return "Needs review";
  };

  return (
    <div className="space-y-3">
      <div>
        <div className="font-medium">
          Selected Products
        </div>
        <div className="text-sm text-muted-foreground">
          Every selected Product must either have physical stock
          recorded or be explicitly confirmed as not found before
          this Stock Count can be completed. Products without an
          existing system stock balance can be counted here as
          opening stock.
        </div>
      </div>

      {count.scope_products.length === 0 ? (
        <EmptyState
          title="No selected Products"
          description="This Stock Count has no persisted selected Product scope."
        />
      ) : (
        <div className="overflow-x-auto rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Product</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Physical Lines</TableHead>
                <TableHead>Confirmation</TableHead>
                <TableHead className="text-right">
                  Action
                </TableHead>
              </TableRow>
            </TableHeader>

            <TableBody>
              {count.scope_products.map(
                (scopeProduct) => (
                  <TableRow
                    key={scopeProduct.product.id}
                  >
                    <TableCell>
                      <div className="font-medium">
                        {scopeProduct.product.name}
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {
                          scopeProduct.product
                            .internal_sku
                        }
                      </div>
                    </TableCell>

                    <TableCell>
                      <Badge
                        variant={
                          scopeProduct.resolution_status ===
                          "unresolved"
                            ? "outline"
                            : "secondary"
                        }
                      >
                        {statusLabel(scopeProduct)}
                      </Badge>
                    </TableCell>

                    <TableCell>
                      {
                        scopeProduct
                          .physical_line_count
                      }
                    </TableCell>

                    <TableCell>
                      {scopeProduct.no_stock_confirmed_at ? (
                        <div className="text-sm">
                          <div>
                            {dateTimeLabel(
                              scopeProduct
                                .no_stock_confirmed_at,
                            )}
                          </div>
                          <div className="text-xs text-muted-foreground">
                            {
                              scopeProduct
                                .no_stock_confirmed_by
                                ?.name ??
                              scopeProduct
                                .no_stock_confirmed_by
                                ?.username ??
                              "Unknown user"
                            }
                          </div>
                        </div>
                      ) : (
                        <span className="text-muted-foreground">
                          —
                        </span>
                      )}
                    </TableCell>

                    <TableCell className="text-right">
                      {count.status === "open" ? (
                        <div className="flex flex-wrap justify-end gap-2">
                          {scopeProduct.resolution_status ===
                          "unresolved" ? (
                            <>
                              <Button
                                type="button"
                                size="sm"
                                onClick={() =>
                                  onRecordPhysicalStock(
                                    scopeProduct.product,
                                  )
                                }
                              >
                                Record physical stock
                              </Button>

                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                onClick={() =>
                                  setConfirmationTarget(
                                    scopeProduct,
                                  )
                                }
                                disabled={
                                  confirmNoStock.isPending
                                }
                              >
                                Confirm no stock found
                              </Button>
                            </>
                          ) : scopeProduct.resolution_status ===
                              "physical_lines" &&
                            (
                              scopeProduct.product.track_batches ||
                              scopeProduct.product.track_expiry
                            ) ? (
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() =>
                                onRecordPhysicalStock(
                                  scopeProduct.product,
                                )
                              }
                            >
                              Add another batch
                            </Button>
                          ) : (
                            <span className="text-sm text-muted-foreground">
                              Resolved
                            </span>
                          )}
                        </div>
                      ) : (
                        <span className="text-sm text-muted-foreground">
                          Resolved
                        </span>
                      )}
                    </TableCell>
                  </TableRow>
                ),
              )}
            </TableBody>
          </Table>
        </div>
      )}

      <AlertDialog
        open={Boolean(confirmationTarget)}
        onOpenChange={(open) => {
          if (
            !open &&
            !confirmNoStock.isPending
          ) {
            setConfirmationTarget(null);
          }
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Confirm no stock found
            </AlertDialogTitle>

            <AlertDialogDescription>
              Confirm that no physical stock was found for{" "}
              <strong>
                {
                  confirmationTarget?.product
                    .name
                }
              </strong>
              . This confirmation is recorded with your user and
              timestamp and will allow this selected Product to be
              resolved without creating a physical count line.
            </AlertDialogDescription>
          </AlertDialogHeader>

          <AlertDialogFooter>
            <AlertDialogCancel
              disabled={
                confirmNoStock.isPending
              }
            >
              Keep reviewing
            </AlertDialogCancel>

            <AlertDialogAction
              onClick={confirm}
              disabled={
                confirmNoStock.isPending
              }
            >
              Confirm no stock found
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}


function StockCountItemsTable({
  count,
  isOpen,
  onLineUpdated,
}: {
  count: StockCount;
  isOpen: boolean;
  onLineUpdated: () => void;
}) {
  const updateItem = useUpdateStockCountItem();

  const exposesSystemQuantities =
    count.status !== "open" ||
    count.count_mode === "visible";

  const availableFilters = useMemo(
    () => {
      if (count.status === "completed") {
        return REVIEW_FILTERS;
      }

      return exposesSystemQuantities
        ? ITEM_FILTERS
        : ITEM_FILTERS.filter(
            (option) =>
              option.value !== "variance",
          );
    },
    [
      count.status,
      exposesSystemQuantities,
    ],
  );

  const [
    search,
    setSearch,
  ] = useState("");
  const [
    filter,
    setFilter,
  ] = useState<ItemFilter>("all");

  const [
    sort,
    setSort,
  ] = useState<ItemSort>(
    count.status === "completed"
      ? "absolute_variance"
      : "line",
  );

  const [
    drafts,
    setDrafts,
  ] = useState<Record<string, string>>(
    () =>
      Object.fromEntries(
        count.items.map((item) => [
          item.id,
          item.counted_unit_quantity ??
            item.counted_quantity ??
            "",
        ]),
      ),
  );

  const [
    unitSelections,
    setUnitSelections,
  ] = useState<Record<string, string>>(
    () =>
      Object.fromEntries(
        count.items.map((item) => [
          item.id,
          item.counted_product_unit_id ?? "",
        ]),
      ),
  );

  const [
    pendingItemId,
    setPendingItemId,
  ] = useState<string | null>(null);

  const physicalCountInputRefs = useRef<
    Record<string, HTMLInputElement | null>
  >({});

  const visibleItems = useMemo(
    () => {
      const filtered = count.items.filter(
        (item) => {
          const query =
            search.trim().toLowerCase();

          const matchesSearch =
            query.length === 0 ||
            item.product.name
              .toLowerCase()
              .includes(query) ||
            item.product.internal_sku
              .toLowerCase()
              .includes(query) ||
            item.product.barcodes.some((barcode) =>
              barcode.toLowerCase().includes(query),
            ) ||
            (
              item.batch?.batch_number ??
              item.observed_batch_number ??
              ""
            )
              .toLowerCase()
              .includes(query);

          const variance = numericQuantity(
            item.variance_quantity,
          );

          const matchesFilter =
            filter === "all" ||
            (
              filter === "counted" &&
              item.counted_quantity !== null
            ) ||
            (
              filter === "uncounted" &&
              item.counted_quantity === null
            ) ||
            (
              filter === "variance" &&
              exposesSystemQuantities &&
              variance !== 0 &&
              item.counted_quantity !== null
            ) ||
            (
              filter === "shortage" &&
              exposesSystemQuantities &&
              variance < 0
            ) ||
            (
              filter === "overage" &&
              exposesSystemQuantities &&
              variance > 0
            ) ||
            (
              filter === "matched" &&
              exposesSystemQuantities &&
              variance === 0 &&
              item.counted_quantity !== null
            ) ||
            (
              filter === "expired" &&
              stockCountItemIsExpired(item)
            );

          return matchesSearch && matchesFilter;
        },
      );

      return [...filtered].sort(
        (left, right) => {
          if (sort === "line") {
            return (
              left.line_number -
              right.line_number
            );
          }

          const leftVariance =
            numericQuantity(
              left.variance_quantity,
            );

          const rightVariance =
            numericQuantity(
              right.variance_quantity,
            );

          if (sort === "shortage") {
            return (
              leftVariance -
              rightVariance
            );
          }

          if (sort === "overage") {
            return (
              rightVariance -
              leftVariance
            );
          }

          return (
            Math.abs(rightVariance) -
            Math.abs(leftVariance)
          );
        },
      );
    },
    [
      count.items,
      exposesSystemQuantities,
      filter,
      search,
      sort,
    ],
  );

  const nextUncountedItemId = (
    currentItemId: string,
  ): string | null => {
    const currentIndex = visibleItems.findIndex(
      (item) => item.id === currentItemId,
    );

    if (currentIndex < 0) {
      return null;
    }

    const nextItem = visibleItems
      .slice(currentIndex + 1)
      .find(
        (item) =>
          item.counted_quantity === null,
      );

    return nextItem?.id ?? null;
  };

  const focusPhysicalCountInput = (
    itemId: string,
  ) => {
    window.requestAnimationFrame(() => {
      const input =
        physicalCountInputRefs.current[itemId];

      if (!input) {
        return;
      }

      input.focus();
      input.select();
    });
  };

  const saveItem = (
    item: StockCountItem,
    options?: {
      focusNextUncounted?: boolean;
    },
  ) => {
    const draft = (drafts[item.id] ?? "").trim();
    if (!draft) {
      toast.error("Enter a Physical Count before saving. Blank means not counted.");
      return;
    }
    if (!decimalInputIsValid(draft)) {
      toast.error("Physical Count must be a non-negative decimal.");
      return;
    }

    const nextItemId =
      options?.focusNextUncounted
        ? nextUncountedItemId(item.id)
        : null;

    setPendingItemId(item.id);

    updateItem.mutate(
      {
        countId: count.id,
        itemId: item.id,
        payload: {
          counted_quantity: draft,
          ...(unitSelections[item.id]
            ? {
                product_unit_id:
                  unitSelections[item.id],
              }
            : {}),
        },
      },
      {
        onSuccess: () => {
          if (!options?.focusNextUncounted) {
            toast.success("Count line saved.");
          }

          setPendingItemId(null);

          if (nextItemId) {
            focusPhysicalCountInput(
              nextItemId,
            );
          }
        },
        onError: (error) => {
          toast.error(errorMessage(error));
          setPendingItemId(null);
          onLineUpdated();
        },
      },
    );
  };

  const reviewCounts =
    stockCountReviewCounts(count);

  return (
    <div className="space-y-3">
      {count.status === "completed" ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <SummaryBlock
            label="Variance Lines"
            value={`${count.summary.variance_items ?? 0}`}
            detail="Lines that would change inventory"
          />

          <SummaryBlock
            label="Shortage Lines"
            value={`${count.summary.negative_variance_items ?? 0}`}
            detail="Counted below expected quantity"
          />

          <SummaryBlock
            label="Overage Lines"
            value={`${count.summary.positive_variance_items ?? 0}`}
            detail="Counted above expected quantity"
          />

          <SummaryBlock
            label="Matched Lines"
            value={`${reviewCounts.matchedItems}`}
            detail="No quantity difference"
          />

          <SummaryBlock
            label="Expired Variances"
            value={`${reviewCounts.expiredVarianceItems}`}
            detail="Variance lines involving expired stock"
          />
        </div>
      ) : null}

      <PageToolbar>
        <div className="w-full space-y-3">
          <div
            className={
              count.status === "completed"
                ? "grid gap-3 lg:grid-cols-[minmax(240px,1fr)_200px]"
                : "grid gap-3 md:grid-cols-[minmax(240px,1fr)_180px]"
            }
          >
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={search}
                onChange={(event) =>
                  setSearch(event.target.value)
                }
                placeholder="Filter Product, SKU, or batch"
                className="pl-8"
              />
            </div>

            {count.status === "completed" ? (
              <NativeSelect
                value={sort}
                onChange={(value) =>
                  setSort(value as ItemSort)
                }
                placeholder="Sort"
                options={ITEM_SORT_OPTIONS}
              />
            ) : (
              <NativeSelect
                value={filter}
                onChange={(value) =>
                  setFilter(value as ItemFilter)
                }
                placeholder="All"
                options={availableFilters}
              />
            )}
          </div>

          {count.status === "completed" ? (
            <div className="flex flex-wrap gap-2">
              {availableFilters.map((option) => (
                <Button
                  key={option.value}
                  type="button"
                  size="sm"
                  variant={
                    filter === option.value
                      ? "default"
                      : "outline"
                  }
                  onClick={() =>
                    setFilter(option.value)
                  }
                >
                  {option.label}
                </Button>
              ))}
            </div>
          ) : null}
        </div>
      </PageToolbar>

      {visibleItems.length === 0 ? (
        <EmptyState
          icon={<ClipboardList className="h-12 w-12" />}
          title="No count lines matched"
          description="Adjust the local item filters to show more persisted count lines."
        />
      ) : (
        <div className="overflow-x-auto rounded-md border">
          <Table className="min-w-[1380px]">
            <TableHeader>
              <TableRow>
                <TableHead>Product</TableHead>
                <TableHead>Batch</TableHead>
                <TableHead>Expiry</TableHead>
                {exposesSystemQuantities ? (
                  <>
                    <TableHead className="text-right">
                      Snapshot Qty
                    </TableHead>
                    <TableHead className="text-right">
                      Expected Qty
                    </TableHead>
                  </>
                ) : null}
                <TableHead>Physical Count</TableHead>
                <TableHead>Unit</TableHead>
                {exposesSystemQuantities ? (
                  <TableHead>Variance</TableHead>
                ) : null}
                <TableHead>Counted By / At</TableHead>
                <TableHead className="text-right">Action</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {visibleItems.map((item) => {
                const isPending = pendingItemId === item.id;
                return (
                  <TableRow key={item.id}>
                    <TableCell className="whitespace-normal">
                      <div className="font-medium">
                        {item.product.name}
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {item.product.internal_sku}
                      </div>
                    </TableCell>
                    <TableCell>
                      <div className="space-y-1">
                        <div>
                          {item.batch?.batch_number ??
                            item.observed_batch_number ??
                            "—"}
                        </div>
                        {item.source_type === "discovered" ? (
                          <Badge variant="outline">
                            Discovered
                          </Badge>
                        ) : null}
                      </div>
                    </TableCell>
                    <TableCell>
                      <div className="space-y-1">
                        <div>
                          {dateLabel(
                            item.batch?.expiry_date ??
                              item.observed_expiry_date ??
                              null,
                          )}
                        </div>
                        {stockCountItemIsExpired(item) ? (
                          <Badge variant="outline">Expired</Badge>
                        ) : null}
                      </div>
                    </TableCell>
                    {exposesSystemQuantities ? (
                      <>
                        <TableCell className="text-right">
                          {quantity(item.snapshot_quantity)}
                        </TableCell>
                        <TableCell className="text-right">
                          {quantity(item.expected_quantity)}
                        </TableCell>
                      </>
                    ) : null}
                    <TableCell>
                      <div className="space-y-1">
                        <Label
                          htmlFor={`physical-count-${item.id}`}
                          className="sr-only"
                        >
                          Physical Count for {item.product.name}
                        </Label>
                        <Input
                          ref={(element) => {
                            physicalCountInputRefs.current[
                              item.id
                            ] = element;
                          }}
                          id={`physical-count-${item.id}`}
                          inputMode="decimal"
                          value={drafts[item.id] ?? ""}
                          onChange={(event) =>
                            setDrafts((current) => ({
                              ...current,
                              [item.id]: event.target.value,
                            }))
                          }
                          onKeyDown={(event) => {
                            if (
                              event.key === "Enter" &&
                              isOpen &&
                              !isPending
                            ) {
                              event.preventDefault();

                              saveItem(item, {
                                focusNextUncounted: true,
                              });
                            }
                          }}
                          placeholder="Not counted"
                          disabled={!isOpen || isPending}
                        />
                        <div className="text-xs text-muted-foreground">
                          Blank is not counted. 0 is physically zero.
                        </div>
                      </div>
                    </TableCell>

                    <TableCell>
                      {isOpen ? (
                        <StockCountUnitSelector
                          productId={item.product.id}
                          value={
                            unitSelections[item.id] ?? ""
                          }
                          quantityValue={
                            drafts[item.id] ?? ""
                          }
                          onChange={(productUnitId) =>
                            setUnitSelections(
                              (current) => ({
                                ...current,
                                [item.id]:
                                  productUnitId,
                              }),
                            )
                          }
                          disabled={isPending}
                        />
                      ) : (
                        <div className="space-y-0.5 text-sm">
                          <div>
                            {item.counted_unit_name ??
                              item.counted_unit_code ??
                              "Base quantity"}
                          </div>

                          {item.counted_unit_quantity !== null &&
                          item.counted_quantity !== null &&
                          item.counted_conversion_factor_to_base !== null &&
                          item.counted_product_unit_id ? (
                            <div className="text-xs text-muted-foreground">
                              {quantity(
                                item.counted_unit_quantity,
                              )}{" "}
                              {item.counted_unit_name ??
                                item.counted_unit_code ??
                                "unit"}
                              {" = "}
                              {quantity(
                                item.counted_quantity,
                              )}{" "}
                              base units
                            </div>
                          ) : null}
                        </div>
                      )}
                    </TableCell>

                    {exposesSystemQuantities ? (
                      <TableCell>
                        <Badge
                          variant={varianceBadgeVariant(
                            item.variance_quantity,
                          )}
                        >
                          {varianceLabel(item.variance_quantity)}
                        </Badge>
                      </TableCell>
                    ) : null}
                    <TableCell>
                      <div>
                        {item.counted_by?.name ??
                          item.counted_by?.username ??
                          "Not counted"}
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {dateTimeLabel(item.counted_at)}
                      </div>
                    </TableCell>
                    <TableCell className="text-right">
                      {isOpen ? (
                        <Button
                          type="button"
                          size="sm"
                          onClick={() => saveItem(item)}
                          disabled={isPending || updateItem.isPending}
                        >
                          Save
                        </Button>
                      ) : (
                        <Badge variant="outline">Read-only</Badge>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}

function DetailBlock({
  label,
  value,
}: {
  label: string;
  value: ReactNode;
}) {
  return (
    <div className="space-y-1 rounded-md border p-3">
      <div className="text-xs uppercase text-muted-foreground">
        {label}
      </div>
      <div className="text-sm font-medium">
        {value}
      </div>
    </div>
  );
}

function SummaryBlock({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail?: string;
}) {
  return (
    <div className="space-y-1 rounded-md border p-3">
      <div className="text-xs uppercase text-muted-foreground">
        {label}
      </div>
      <div className="text-lg font-semibold">
        {value}
      </div>
      {detail ? (
        <div className="text-xs text-muted-foreground">
          {detail}
        </div>
      ) : null}
    </div>
  );
}

function NativeSelect({
  value,
  onChange,
  options,
  placeholder,
}: {
  value: string;
  onChange: (value: string) => void;
  options: Array<{
    value: string;
    label: string;
  }>;
  placeholder: string;
}) {
  return (
    <select
      value={value}
      onChange={(event) => onChange(event.target.value)}
      className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
    >
      <option value="">
        {placeholder}
      </option>
      {options.map((option) => (
        <option
          key={option.value}
          value={option.value}
        >
          {option.label}
        </option>
      ))}
    </select>
  );
}

export default StockCountDetailPage;
