import { useMutation, useQueryClient } from "@tanstack/react-query";

import { useQueryScope } from "@/hooks/useQueryScope";
import { invalidateProducts } from "@/lib/queryInvalidation";
import { productService } from "@/services/products";
import type {
  CreateProductCodeRequest,
  UpdateProductCodeRequest,
} from "@/types/requests";
import type { Product } from "@/types/entities";

type ManageProductCodeVariables =
  | {
      action: "create";
      productId: string;
      payload: CreateProductCodeRequest;
    }
  | {
      action: "update";
      productId: string;
      codeId: string;
      payload: UpdateProductCodeRequest;
    }
  | {
      action: "delete";
      productId: string;
      codeId: string;
    };

export function useManageProductCodes() {
  const queryClient = useQueryClient();
  const { tenantScope } = useQueryScope();

  return useMutation<Product, Error, ManageProductCodeVariables>({
    mutationFn: (variables) => {
      if (!tenantScope) {
        throw new Error(
          "Tenant scope is required to manage product barcodes.",
        );
      }

      switch (variables.action) {
        case "create":
          return productService.createProductCode(
            variables.productId,
            variables.payload,
          );
        case "update":
          return productService.updateProductCode(
            variables.productId,
            variables.codeId,
            variables.payload,
          );
        case "delete":
          return productService.deleteProductCode(
            variables.productId,
            variables.codeId,
          );
        default: {
          const exhaustive: never = variables;
          throw new Error(`Unsupported product-code operation: ${exhaustive}`);
        }
      }
    },
    onSuccess: async () => {
      if (tenantScope) {
        await invalidateProducts(queryClient, tenantScope);
      }
    },
  });
}

export default useManageProductCodes;
