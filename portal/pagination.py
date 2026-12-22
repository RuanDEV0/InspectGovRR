"""Paginação das listas públicas."""


def nearest_page(paginator, raw):
    """A página pedida na URL ou a válida mais próxima; texto que não é número abre a primeira.

    `Paginator.get_page` manda zero e negativos para a última página, por isso não serve aqui.
    """
    try:
        number = int(raw)
    except (TypeError, ValueError):
        number = 1
    return paginator.page(min(max(number, 1), paginator.num_pages))
