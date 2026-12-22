import { lazy } from "react";

const LoginPage = lazy(() =>
  import("@/features/auth/LoginPage").then((module) => ({
    default: module.LoginPage,
  })),
);

const CustomersPage = lazy(() =>
  import("@/features/customers").then((module) => ({
    default: module.CustomersPage,
  })),
);

const DashboardPage = lazy(() =>
  import("@/features/dashboard").then((module) => ({
    default: module.DashboardPage,
  })),
);

const {
  CreateStockCountPage,
  CreateStockAdjustmentPage,
  GoodsReceiptDetailPage,
  GoodsReceiptHistoryPage,
  InventoryPage,
  ReceiveStockPage,
  StockAdjustmentDetailPage,
  StockAdjustmentsPage,
  StockCountDetailPage,
  StockCountsPage,
} = {
  CreateStockCountPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.CreateStockCountPage,
    })),
  ),
  CreateStockAdjustmentPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.CreateStockAdjustmentPage,
    })),
  ),
  GoodsReceiptDetailPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.GoodsReceiptDetailPage,
    })),
  ),
  GoodsReceiptHistoryPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.GoodsReceiptHistoryPage,
    })),
  ),
  InventoryPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.InventoryPage,
    })),
  ),
  ReceiveStockPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.ReceiveStockPage,
    })),
  ),
  StockAdjustmentDetailPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.StockAdjustmentDetailPage,
    })),
  ),
  StockAdjustmentsPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.StockAdjustmentsPage,
    })),
  ),
  StockCountDetailPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.StockCountDetailPage,
    })),
  ),
  StockCountsPage: lazy(() =>
    import("@/features/inventory").then((module) => ({
      default: module.StockCountsPage,
    })),
  ),
};

const MasterCataloguePage = lazy(() =>
  import("@/features/products/catalogue/pages/MasterCataloguePage").then((module) => ({
    default: module.MasterCataloguePage,
  })),
);
const ProductIntelligencePage = lazy(() =>
  import("@/features/products/pages/ProductIntelligencePage").then((module) => ({
    default: module.ProductIntelligencePage,
  })),
);
const ProductsPage = lazy(() =>
  import("@/features/products/pages/ProductsPage").then((module) => ({
    default: module.ProductsPage,
  })),
);

const PosPage = lazy(() =>
  import("@/features/sales").then((module) => ({
    default: module.PosPage,
  })),
);
const RefundsPage = lazy(() =>
  import("@/features/sales").then((module) => ({
    default: module.RefundsPage,
  })),
);
const SaleReceiptPage = lazy(() =>
  import("@/features/sales").then((module) => ({
    default: module.SaleReceiptPage,
  })),
);
const SalesHistoryPage = lazy(() =>
  import("@/features/sales").then((module) => ({
    default: module.SalesHistoryPage,
  })),
);

const SuppliersPage = lazy(() =>
  import("@/features/suppliers").then((module) => ({
    default: module.SuppliersPage,
  })),
);

const ChartOfAccountsPage = lazy(() =>
  import("@/features/finance").then((module) => ({
    default: module.ChartOfAccountsPage,
  })),
);
const JournalEntriesPage = lazy(() =>
  import("@/features/finance").then((module) => ({
    default: module.JournalEntriesPage,
  })),
);

const AdministrationUsersPage = lazy(() =>
  import("@/features/administration/pages/AdministrationUsersPage"),
);

const OfficeDashboardPage = lazy(() =>
  import("@/features/office/dashboard/OfficeDashboardPage").then(
    (module) => ({ default: module.OfficeDashboardPage }),
  ),
);
const OfficeLoginPage = lazy(() =>
  import("@/features/office/auth").then((module) => ({
    default: module.OfficeLoginPage,
  })),
);

const {
  BrandsPage,
  CategoriesPage,
  DataQualityPage,
  MasterItemDetailPage,
  MasterItemsPage,
  ReviewQueuePage,
} = {
  BrandsPage: lazy(() =>
    import("@/features/office/catalogue").then((module) => ({
      default: module.BrandsPage,
    })),
  ),
  CategoriesPage: lazy(() =>
    import("@/features/office/catalogue").then((module) => ({
      default: module.CategoriesPage,
    })),
  ),
  DataQualityPage: lazy(() =>
    import("@/features/office/catalogue").then((module) => ({
      default: module.DataQualityPage,
    })),
  ),
  MasterItemDetailPage: lazy(() =>
    import("@/features/office/catalogue").then((module) => ({
      default: module.MasterItemDetailPage,
    })),
  ),
  MasterItemsPage: lazy(() =>
    import("@/features/office/catalogue").then((module) => ({
      default: module.MasterItemsPage,
    })),
  ),
  ReviewQueuePage: lazy(() =>
    import("@/features/office/catalogue").then((module) => ({
      default: module.ReviewQueuePage,
    })),
  ),
};

const CatalogueSupplierDetailPage = lazy(() =>
  import("@/features/office/suppliers").then((module) => ({
    default: module.CatalogueSupplierDetailPage,
  })),
);
const CatalogueSuppliersPage = lazy(() =>
  import("@/features/office/suppliers").then((module) => ({
    default: module.CatalogueSuppliersPage,
  })),
);

export {
  LoginPage,
  CustomersPage,
  DashboardPage,
  CreateStockCountPage,
  CreateStockAdjustmentPage,
  GoodsReceiptDetailPage,
  GoodsReceiptHistoryPage,
  InventoryPage,
  ReceiveStockPage,
  StockAdjustmentDetailPage,
  StockAdjustmentsPage,
  StockCountDetailPage,
  StockCountsPage,
  MasterCataloguePage,
  ProductIntelligencePage,
  ProductsPage,
  PosPage,
  RefundsPage,
  SaleReceiptPage,
  SalesHistoryPage,
  SuppliersPage,
  ChartOfAccountsPage,
  JournalEntriesPage,
  AdministrationUsersPage,
  OfficeDashboardPage,
  OfficeLoginPage,
  BrandsPage,
  CategoriesPage,
  DataQualityPage,
  MasterItemDetailPage,
  MasterItemsPage,
  ReviewQueuePage,
  CatalogueSupplierDetailPage,
  CatalogueSuppliersPage,
};
