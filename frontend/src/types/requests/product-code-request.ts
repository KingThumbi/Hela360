/**
 * Product identifier management requests.
 *
 * Product codes are managed separately from ordinary product master-data
 * updates so barcode changes cannot mutate stock or transaction records.
 */
export interface CreateProductCodeRequest {
  code_type: string;
  code_value: string;
  product_unit_id?: string | null;
  is_primary?: boolean;
}

export interface UpdateProductCodeRequest {
  code_type?: string;
  code_value?: string;
  product_unit_id?: string | null;
  is_primary?: boolean;
}
