/**
 * ============================================================================
 * Hela360 Product Query Hooks
 * ============================================================================
 *
 * Central export surface for all product-related query hooks.
 *
 * This module provides the complete query and mutation interface for the
 * Products domain.
 *
 * ============================================================================
 */

export {
  useProducts,
} from "./useProducts";

export {
  useProduct,
} from "./useProduct";

export {
  useCreateProduct,
} from "./useCreateProduct";

export {
  useProductByCode,
} from "./useProductByCode";
export {
  useProductUnits,
} from "./useProductUnits";
export {
  useProductTaxCodes,
} from "./useProductTaxCodes";

export {
  useUpdateProduct,
} from "./useUpdateProduct";

export {
  useArchiveProduct,
} from "./useArchiveProduct";

export {
  useRestoreProduct,
} from "./useRestoreProduct";

export {
  useDeleteProduct,
} from "./useDeleteProduct";

export {
  useCreateProductUnit,
} from "./useCreateProductUnit";

export {
  useUpdateProductUnit,
} from "./useUpdateProductUnit";

export {
  useArchiveProductUnit,
} from "./useArchiveProductUnit";

export {
  useRestoreProductUnit,
} from "./useRestoreProductUnit";

export {
  useProductHistory,
} from "./useProductHistory";

export {
  useProductSalesHistory,
} from "./useProductSalesHistory";

export {
  useProductPurchaseHistory,
} from "./useProductPurchaseHistory";

export {
  useProductSalesPriceTrend,
} from "./useProductSalesPriceTrend";

export {
  useProductPurchasePriceTrend,
} from "./useProductPurchasePriceTrend";

export {
  useProductMovementHistory,
} from "./useProductMovementHistory";

export {
  useProductMovementTimeline,
} from "./useProductMovementTimeline";

export {
  useProductBatchHistory,
} from "./useProductBatchHistory";

export {
  useProductStockCountHistory,
} from "./useProductStockCountHistory";

export {
  useProductStockCountVarianceTrend,
} from "./useProductStockCountVarianceTrend";

export {
  useManageProductCodes,
} from "./useManageProductCodes";
