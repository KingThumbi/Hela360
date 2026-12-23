import { useState } from "react";
import { Barcode, Loader2, Plus, Save, Trash2 } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useManageProductCodes } from "@/hooks/queries/products";
import { useProductUnits } from "@/hooks/queries/products";
import type { Product, ProductUnit } from "@/types/entities";
import type { UpdateProductCodeRequest } from "@/types/requests";

type ProductCode = Product["codes"][number];

interface ProductCodesManagerProps {
  product: Product;
  disabled?: boolean;
}

interface CodeDraft {
  code_type: string;
  code_value: string;
  product_unit_id: string;
  is_primary: boolean;
}

function unitName(unit: ProductUnit): string {
  return unit.unit?.name ?? unit.unit?.code ?? "Unnamed unit";
}

function ProductCodeRow({
  code,
  units,
  disabled,
  busy,
  primaryLocked,
  onSave,
  onRemove,
}: {
  code: ProductCode;
  units: ProductUnit[];
  disabled: boolean;
  busy: boolean;
  primaryLocked: boolean;
  onSave: (codeId: string, payload: UpdateProductCodeRequest) => void;
  onRemove: (codeId: string) => void;
}) {
  const [draft, setDraft] = useState<CodeDraft>({
    code_type: code.code_type,
    code_value: code.code_value,
    product_unit_id: code.product_unit_id ?? "",
    is_primary: code.is_primary,
  });

  const changed =
    draft.code_type.trim() !== code.code_type ||
    draft.code_value.trim() !== code.code_value ||
    (draft.product_unit_id || null) !== code.product_unit_id ||
    draft.is_primary !== code.is_primary;

  const selectableUnits = units.filter(
    (unit) => unit.is_active && unit.can_sell,
  );
  const assignedUnit = code.product_unit_id
    ? units.find((unit) => unit.id === code.product_unit_id)
    : undefined;
  const assignedUnitIsSelectable = selectableUnits.some(
    (unit) => unit.id === code.product_unit_id,
  );

  return (
    <form
      className="grid gap-3 rounded-lg border p-3"
      onSubmit={(event) => {
        event.preventDefault();
        onSave(code.id, {
          code_type: draft.code_type.trim(),
          code_value: draft.code_value.trim(),
          product_unit_id: draft.product_unit_id || null,
          is_primary: draft.is_primary,
        });
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor={`code-type-${code.id}`}>Code type</Label>
          <Input
            id={`code-type-${code.id}`}
            value={draft.code_type}
            disabled={disabled || busy}
            maxLength={20}
            onChange={(event) =>
              setDraft((current) => ({ ...current, code_type: event.target.value }))
            }
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`code-value-${code.id}`}>Barcode / code</Label>
          <Input
            id={`code-value-${code.id}`}
            value={draft.code_value}
            disabled={disabled || busy}
            maxLength={200}
            autoComplete="off"
            onChange={(event) =>
              setDraft((current) => ({ ...current, code_value: event.target.value }))
            }
          />
        </div>
        <div className="space-y-1 sm:col-span-2">
          <Label htmlFor={`code-unit-${code.id}`}>Selling unit (optional)</Label>
          <select
            id={`code-unit-${code.id}`}
            value={draft.product_unit_id}
            disabled={disabled || busy}
            className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
            onChange={(event) =>
              setDraft((current) => ({ ...current, product_unit_id: event.target.value }))
            }
          >
            <option value="">Product-level / not tied to one unit</option>
            {selectableUnits.map((unit) => (
              <option key={unit.id} value={unit.id}>
                {unitName(unit)}{unit.is_base ? " (base unit)" : ""}
              </option>
            ))}
            {code.product_unit_id && !assignedUnitIsSelectable ? (
              <option value={code.product_unit_id}>
                {assignedUnit
                  ? `${unitName(assignedUnit)} (currently assigned; unavailable for new assignments)`
                  : "Currently assigned unit (details unavailable)"}
              </option>
            ) : null}
          </select>
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4 rounded border-input"
            checked={draft.is_primary}
            disabled={disabled || busy || primaryLocked}
            onChange={(event) =>
              setDraft((current) => ({ ...current, is_primary: event.target.checked }))
            }
          />
          Primary code
          {code.is_primary ? <Badge variant="secondary">Current primary</Badge> : null}
          {primaryLocked ? (
            <span className="text-xs text-muted-foreground">
              Required while this is the only code
            </span>
          ) : null}
        </label>
        <div className="flex gap-2">
          <Button type="submit" size="sm" disabled={disabled || busy || !changed || !draft.code_type.trim() || !draft.code_value.trim()}>
            {busy ? <Loader2 className="animate-spin" /> : <Save />}
            Save code
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={disabled || busy} onClick={() => onRemove(code.id)}>
            <Trash2 />
            Remove
          </Button>
        </div>
      </div>
    </form>
  );
}

export function ProductCodesManager({
  product,
  disabled = false,
}: ProductCodesManagerProps) {
  const [codes, setCodes] = useState<ProductCode[]>(product.codes ?? []);
  const [codeType, setCodeType] = useState("barcode");
  const [codeValue, setCodeValue] = useState("");
  const [productUnitId, setProductUnitId] = useState("");
  const [isPrimary, setIsPrimary] = useState((product.codes ?? []).length === 0);

  const unitsQuery = useProductUnits(product.id);
  const units = unitsQuery.data ?? [];
  const mutation = useManageProductCodes();
  const busy = mutation.isPending;

  const handleError = (error: unknown) => {
    toast.error(error instanceof Error ? error.message : "Unable to save product code.");
  };

  const acceptUpdatedProduct = (updated: Product, message: string) => {
    setCodes(updated.codes ?? []);
    toast.success(message);
  };

  const addCode = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const normalizedType = codeType.trim();
    const normalizedValue = codeValue.trim();
    if (!normalizedType || !normalizedValue) {
      toast.error("Enter both a code type and barcode value.");
      return;
    }

    mutation.mutate(
      {
        action: "create",
        productId: product.id,
        payload: {
          code_type: normalizedType,
          code_value: normalizedValue,
          product_unit_id: productUnitId || null,
          is_primary: isPrimary,
        },
      },
      {
        onSuccess: (updated) => {
          acceptUpdatedProduct(updated, "Product barcode added.");
          setCodeValue("");
          setProductUnitId("");
          setIsPrimary(false);
        },
        onError: handleError,
      },
    );
  };

  const saveCode = (codeId: string, payload: UpdateProductCodeRequest) => {
    mutation.mutate(
      { action: "update", productId: product.id, codeId, payload },
      {
        onSuccess: (updated) => acceptUpdatedProduct(updated, "Product code updated."),
        onError: handleError,
      },
    );
  };

  const removeCode = (codeId: string) => {
    if (!window.confirm("Remove this product code? The product and its stock will remain unchanged.")) {
      return;
    }
    mutation.mutate(
      { action: "delete", productId: product.id, codeId },
      {
        onSuccess: (updated) => acceptUpdatedProduct(updated, "Product code removed."),
        onError: handleError,
      },
    );
  };

  return (
    <section className="space-y-4 rounded-lg border p-4" aria-labelledby="product-codes-heading">
      <div className="flex items-start gap-3">
        <Barcode className="mt-0.5 size-5 text-muted-foreground" />
        <div>
          <h3 id="product-codes-heading" className="font-medium">Barcodes &amp; Product Identifiers</h3>
          <p className="text-sm text-muted-foreground">Optional. Add manufacturer barcodes or other codes. Assign a code to a selling unit where needed.</p>
        </div>
      </div>

      {unitsQuery.isError ? (
        <p className="text-sm text-destructive">Unable to load product selling units. Product-level barcode assignment remains available.</p>
      ) : null}

      <div className="space-y-3">
        {codes.map((code) => (
          <ProductCodeRow
            key={`${code.id}:${code.code_value}:${code.code_type}:${code.is_primary}:${code.product_unit_id ?? ""}`}
            code={code}
            units={units}
            disabled={disabled}
            busy={busy}
            primaryLocked={codes.length === 1 && code.is_primary}
            onSave={saveCode}
            onRemove={removeCode}
          />
        ))}
        {codes.length === 0 ? (
          <p className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">No barcode or product identifiers have been assigned.</p>
        ) : null}
      </div>

      <form className="space-y-3 border-t pt-4" onSubmit={addCode}>
        <p className="text-sm font-medium">Add a code</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <Label htmlFor={`new-code-type-${product.id}`}>Code type</Label>
            <Input
              id={`new-code-type-${product.id}`}
              value={codeType}
              disabled={disabled || busy}
              maxLength={20}
              onChange={(event) => setCodeType(event.target.value)}
              placeholder="barcode"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor={`new-code-value-${product.id}`}>Barcode / code value</Label>
            <Input
              id={`new-code-value-${product.id}`}
              value={codeValue}
              disabled={disabled || busy}
              maxLength={200}
              autoComplete="off"
              onChange={(event) => setCodeValue(event.target.value)}
              placeholder="Scan or type the barcode"
            />
          </div>
          <div className="space-y-1 sm:col-span-2">
            <Label htmlFor={`new-code-unit-${product.id}`}>Selling unit (optional)</Label>
            <select
              id={`new-code-unit-${product.id}`}
              value={productUnitId}
              disabled={disabled || busy || unitsQuery.isLoading}
              className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              onChange={(event) => setProductUnitId(event.target.value)}
            >
              <option value="">Product-level / not tied to one unit</option>
              {units.filter((unit) => unit.is_active && unit.can_sell).map((unit) => (
                <option key={unit.id} value={unit.id}>
                  {unitName(unit)}{unit.is_base ? " (base unit)" : ""}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 rounded border-input"
              checked={isPrimary}
              disabled={disabled || busy}
              onChange={(event) => setIsPrimary(event.target.checked)}
            />
            Make primary code
          </label>
          <Button type="submit" disabled={disabled || busy || !codeType.trim() || !codeValue.trim()}>
            {busy ? <Loader2 className="animate-spin" /> : <Plus />}
            Add code
          </Button>
        </div>
      </form>
    </section>
  );
}

export default ProductCodesManager;
