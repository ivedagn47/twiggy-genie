import type { components } from "./schema";

type S = components["schemas"];
export type User = S["UserOut"];
export type Cart = S["CartOut"];
export type CartItem = S["CartItemOut"];
export type Preview = S["OrderPreviewOut"];
export type Order = S["OrderOut"];
export type Diet = S["Diet"];
export type ThreadHistory = S["ThreadOut"];
