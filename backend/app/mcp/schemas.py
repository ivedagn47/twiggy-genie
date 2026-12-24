"""MCP output models. Same as the REST models, except restaurants carry only structured
dataset fields: no description, so no restaurant-written text reaches any MCP client."""

from app.schemas.commerce import CartOut, DishOut, MenuOut, RestaurantInfo, SearchResults


class McpRestaurantMatch(RestaurantInfo):
    min_eta_minutes: int
    matching_dish_count: int
    matching_dishes: list[DishOut]


class McpSearchResults(SearchResults):
    results: list[McpRestaurantMatch]


class McpMenu(MenuOut):
    restaurant: RestaurantInfo


class McpCart(CartOut):
    restaurant: RestaurantInfo | None
