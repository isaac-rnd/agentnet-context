def return_allowed(days, region, member, final_sale, pilot):
    return not final_sale and 0 <= days <= 14
