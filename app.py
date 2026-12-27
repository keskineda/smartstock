import sqlite3
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

# ============================================================
# SMARTSTOCK - Akilli Stok ve Talep Tahminleme Sistemi
# Gelistirilmis Streamlit Web Uygulamasi
# ============================================================

st.set_page_config(
    page_title="SmartStock | Akıllı Stok Yönetimi",
    page_icon="📦",
    layout="wide",
)

DB_PATH = Path(__file__).with_name("smartstock.db")


# ------------------------- VERITABANI -------------------------

def connect():
    return sqlite3.connect(DB_PATH)


def init_db():
    with connect() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                category TEXT DEFAULT '',
                stock INTEGER NOT NULL DEFAULT 0,
                min_stock INTEGER NOT NULL DEFAULT 5,
                unit_cost REAL NOT NULL DEFAULT 0
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                sale_date TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                FOREIGN KEY(product_id) REFERENCES products(id)
            )
        """)


def products_df():
    with connect() as con:
        return pd.read_sql_query(
            "SELECT * FROM products ORDER BY name", con
        )


def sales_df():
    with connect() as con:
        return pd.read_sql_query("""
            SELECT s.id, s.product_id, p.name AS product_name,
                   s.sale_date, s.quantity
            FROM sales s
            JOIN products p ON p.id = s.product_id
            ORDER BY s.sale_date DESC, s.id DESC
        """, con)


def add_product(name, category, stock, minimum, cost):
    with connect() as con:
        con.execute("""
            INSERT INTO products(name, category, stock, min_stock, unit_cost)
            VALUES (?, ?, ?, ?, ?)
        """, (name.strip(), category.strip(), int(stock), int(minimum), float(cost)))


def update_product(product_id, name, category, minimum, cost):
    with connect() as con:
        con.execute("""
            UPDATE products
            SET name=?, category=?, min_stock=?, unit_cost=?
            WHERE id=?
        """, (name.strip(), category.strip(), int(minimum), float(cost), int(product_id)))


def delete_product(product_id):
    with connect() as con:
        con.execute("DELETE FROM sales WHERE product_id=?", (int(product_id),))
        con.execute("DELETE FROM products WHERE id=?", (int(product_id),))


def change_stock(product_id, amount):
    with connect() as con:
        current = con.execute(
            "SELECT stock FROM products WHERE id=?", (product_id,)
        ).fetchone()
        if current is None:
            return False, "Ürün bulunamadı."
        new_stock = int(current[0]) + int(amount)
        if new_stock < 0:
            return False, "Stok sıfırın altına düşemez."
        con.execute(
            "UPDATE products SET stock=? WHERE id=?",
            (new_stock, product_id)
        )
    return True, "Stok güncellendi."


def record_sale(product_id, quantity, sale_day):
    with connect() as con:
        row = con.execute(
            "SELECT stock FROM products WHERE id=?", (product_id,)
        ).fetchone()
        if row is None:
            return False, "Ürün bulunamadı."
        if int(quantity) > int(row[0]):
            return False, "Yetersiz stok. Satış kaydedilmedi."
        con.execute("""
            INSERT INTO sales(product_id, sale_date, quantity)
            VALUES (?, ?, ?)
        """, (product_id, sale_day.isoformat(), int(quantity)))
        con.execute(
            "UPDATE products SET stock=stock-? WHERE id=?",
            (int(quantity), product_id)
        )
    return True, "Satış kaydedildi ve stoktan düşüldü."


# ------------------------- ANALİZ -------------------------

def forecast_from_df(sales_data, product_id, days=30, history_days=90):
    """Son 90 gündeki satış ortalamasını gelecek 30 güne taşır (hızlı versiyon)."""
    if sales_data.empty:
        return None

    today = pd.Timestamp(date.today())
    start = today - pd.Timedelta(days=history_days - 1)

    selected = sales_data[
        (sales_data["product_id"] == product_id)
        & (sales_data["sale_date"] >= start)
        & (sales_data["sale_date"] <= today)
    ]
    total = int(selected["quantity"].sum())
    daily_avg = total / history_days
    return {
        "total": total,
        "daily_average": daily_avg,
        "forecast": int(round(daily_avg * days)),
    }


def order_quantity(stock, forecast, minimum):
    # Tahmini talep + minimum stok tamponu - mevcut stok
    return max(0, int(round(forecast + minimum - stock)))


# ------------------------- DEMO VERISI -------------------------

def create_demo_data():
    demo_products = [
        ("Şeker (1 kg)", "Gıda", 18, 10, 48.0),
        ("Un (1 kg)", "Gıda", 45, 15, 32.0),
        ("Pirinç (1 kg)", "Gıda", 12, 10, 75.0),
        ("Makarna (500 g)", "Gıda", 80, 20, 28.0),
        ("Süt (1 L)", "İçecek", 6, 15, 42.0),
        ("Ayçiçek Yağı (1 L)", "Gıda", 20, 10, 115.0),
    ]
    with connect() as con:
        count = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if count:
            return False
        for item in demo_products:
            con.execute("""
                INSERT INTO products(name, category, stock, min_stock, unit_cost)
                VALUES (?, ?, ?, ?, ?)
            """, item)

        ids = con.execute("SELECT id, name FROM products").fetchall()
        rng = random.Random(42)
        for product_id, product_name in ids:
            for offset in range(89, -1, -1):
                qty = rng.randint(0, 5)
                if product_name == "Şeker":
                    qty = rng.randint(1, 5)
                if qty:
                    day = date.today() - timedelta(days=offset)
                    con.execute("""
                        INSERT INTO sales(product_id, sale_date, quantity)
                        VALUES (?, ?, ?)
                    """, (product_id, day.isoformat(), qty))
    return True


# ------------------------- CSV AKTARIMI -------------------------

def import_csv(upload):
    df = pd.read_csv(upload)
    required = {"product_name", "date", "quantity"}
    if not required.issubset(df.columns):
        raise ValueError(
            "CSV dosyasında product_name, date ve quantity sütunları olmalı."
        )

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["quantity"] = pd.to_numeric(df["quantity"], errors="coerce")
    imported, skipped = 0, 0

    with connect() as con:
        for _, row in df.iterrows():
            name = str(row["product_name"]).strip()
            product = con.execute(
                "SELECT id FROM products WHERE name=?", (name,)
            ).fetchone()

            qty = row["quantity"]
            sale_date = row["date"]

            if (
                not product
                or pd.isna(qty)
                or pd.isna(sale_date)
                or qty <= 0
                or float(qty) != int(qty)
            ):
                skipped += 1
                continue

            # CSV geçmiş satışları analiz için eklenir; mevcut stoktan düşülmez.
            con.execute("""
                INSERT INTO sales(product_id, sale_date, quantity)
                VALUES (?, ?, ?)
            """, (product[0], sale_date.date().isoformat(), int(qty)))
            imported += 1

    return imported, skipped


# ------------------------- UYGULAMA BAŞLATMA -------------------------

init_db()
# İlk açılışta veritabanı boşsa otomatik örnek veri yükle
create_demo_data()

st.title("📦 SmartStock")
st.caption("Akıllı Stok, Talep Tahmini ve Sipariş Yönetim Sistemi")

with st.sidebar:
    st.title("📦 SmartStock")
    page = st.radio(
        "Menü",
        [
            "Genel Bakış",
            "Stok Yönetimi",
            "Satış İşlemleri",
            "Talep Tahmini",
            "Sipariş Önerileri",
        ],
    )
    st.divider()
    if st.button("Örnek verileri yükle", use_container_width=True):
        if create_demo_data():
            st.success("Örnek ürün ve satış verileri eklendi.")
            st.rerun()
        else:
            st.warning("Veritabanında ürünler zaten var; örnek veri eklenmedi.")
    st.caption("Web sürümü • Streamlit")

products = products_df()
sales = sales_df()
if not sales.empty:
    sales["sale_date"] = pd.to_datetime(sales["sale_date"], errors="coerce")

# ========================= GENEL BAKIŞ =========================
if page == "Genel Bakış":
    st.subheader("Genel Bakış")

    # Kategori filtresi
    if not products.empty:
        cats = ["Tümü"] + sorted([c for c in products["category"].dropna().unique() if c])
        selected_cat = st.selectbox("Kategori filtresi", cats)
        if selected_cat != "Tümü":
            view_products = products[products["category"] == selected_cat]
        else:
            view_products = products
    else:
        view_products = products

    total_products = len(view_products)
    total_stock = int(view_products["stock"].sum()) if not view_products.empty else 0
    total_value = float((view_products["stock"] * view_products["unit_cost"]).sum()) if not view_products.empty else 0.0
    critical_count = (
        int((view_products["stock"] <= view_products["min_stock"]).sum())
        if not view_products.empty else 0
    )

    if not sales.empty and not view_products.empty:
        cutoff = pd.Timestamp(date.today()) - pd.Timedelta(days=29)
        valid_ids = set(view_products["id"].tolist())
        last_30 = sales[(sales["sale_date"] >= cutoff) & (sales["product_id"].isin(valid_ids))]
        recent_sales = int(last_30["quantity"].sum())
    else:
        recent_sales = 0

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Toplam ürün", total_products)
    c2.metric("Toplam stok", f"{total_stock:,}")
    c3.metric("Stok değeri", f"{total_value:,.0f} TL")
    c4.metric("Kritik ürün", critical_count)
    c5.metric("Son 30 gün satış", f"{recent_sales:,}")

    st.divider()
    left, right = st.columns(2)

    with left:
        st.markdown("#### Stok miktarları")
        if view_products.empty:
            st.info("Gösterilecek ürün yok.")
        else:
            chart = view_products.set_index("name")[["stock"]]
            st.bar_chart(chart)

    with right:
        st.markdown("#### Kritik stok uyarıları")
        if view_products.empty:
            st.info("Gösterilecek ürün bulunmuyor.")
        else:
            critical = view_products[view_products["stock"] <= view_products["min_stock"]]
            if critical.empty:
                st.success("Kritik stok seviyesinde ürün bulunmuyor.")
            else:
                st.dataframe(
                    critical[["name", "category", "stock", "min_stock"]].rename(
                        columns={
                            "name": "Ürün",
                            "category": "Kategori",
                            "stock": "Mevcut stok",
                            "min_stock": "Minimum stok",
                        }
                    ),
                    hide_index=True,
                    use_container_width=True,
                )

# ========================= STOK YÖNETİMİ =========================
elif page == "Stok Yönetimi":
    st.subheader("Stok Yönetimi")

    tab1, tab2, tab3 = st.tabs(["Kayıtlı Ürünler & Stok Düzeltme", "Yeni Ürün Ekle", "Ürün Düzenle / Sil"])

    with tab1:
        products = products_df()
        if products.empty:
            st.info("Henüz ürün eklenmedi.")
        else:
            st.dataframe(
                products[["id", "name", "category", "stock", "min_stock", "unit_cost"]].rename(
                    columns={
                        "id": "No",
                        "name": "Ürün",
                        "category": "Kategori",
                        "stock": "Stok",
                        "min_stock": "Minimum stok",
                        "unit_cost": "Birim maliyet (TL)",
                    }
                ),
                hide_index=True,
                use_container_width=True,
            )

            st.markdown("#### Hızlı stok giriş / düzeltme")
            options = {
                f"{r['name']} (mevcut: {r['stock']})": int(r["id"])
                for _, r in products.iterrows()
            }
            with st.form("stock_update_form"):
                selected_label = st.selectbox("Ürün", list(options.keys()))
                amount = st.number_input(
                    "Stok değişimi (+ ekleme, - azaltma)",
                    value=0,
                    step=1,
                )
                update = st.form_submit_button("Stoku güncelle")
            if update:
                if amount == 0:
                    st.warning("Lütfen sıfırdan farklı bir miktar gir.")
                else:
                    ok, message = change_stock(options[selected_label], int(amount))
                    if ok:
                        st.success(message)
                        st.rerun()
                    else:
                        st.error(message)

    with tab2:
        st.markdown("#### Yeni ürün ekle")
        with st.form("add_product_form", clear_on_submit=True):
            col1, col2 = st.columns(2)
            name = col1.text_input("Ürün adı")
            category = col2.text_input("Kategori")
            col3, col4, col5 = st.columns(3)
            stock = col3.number_input("Başlangıç stoku", min_value=0, step=1)
            minimum = col4.number_input("Minimum stok seviyesi", min_value=0, value=5, step=1)
            cost = col5.number_input("Birim maliyet (TL)", min_value=0.0, step=1.0)
            submitted = st.form_submit_button("Ürünü kaydet", use_container_width=True)

        if submitted:
            if not name.strip():
                st.error("Ürün adı boş bırakılamaz.")
            else:
                try:
                    add_product(name, category, stock, minimum, cost)
                    st.success("Ürün eklendi.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("Bu isimde bir ürün zaten kayıtlı.")

    with tab3:
        products = products_df()
        if products.empty:
            st.info("Düzenlenecek ürün bulunmuyor.")
        else:
            st.markdown("#### Ürün bilgilerini güncelle")
            edit_options = {
                f"{r['name']} (#{r['id']})": int(r["id"])
                for _, r in products.iterrows()
            }
            selected_edit_label = st.selectbox("Düzenlenecek ürün", list(edit_options.keys()))
            selected_id = edit_options[selected_edit_label]
            prod_row = products[products["id"] == selected_id].iloc[0]

            with st.form("edit_product_form"):
                c1, c2 = st.columns(2)
                new_name = c1.text_input("Ürün adı", value=prod_row["name"])
                new_cat = c2.text_input("Kategori", value=prod_row["category"])
                c3, c4 = st.columns(2)
                new_min = c3.number_input("Minimum stok seviyesi", min_value=0, value=int(prod_row["min_stock"]), step=1)
                new_cost = c4.number_input("Birim maliyet (TL)", min_value=0.0, value=float(prod_row["unit_cost"]), step=1.0)
                save_edit = st.form_submit_button("Değişiklikleri kaydet", use_container_width=True)

            if save_edit:
                if not new_name.strip():
                    st.error("Ürün adı boş bırakılamaz.")
                else:
                    try:
                        update_product(selected_id, new_name, new_cat, new_min, new_cost)
                        st.success("Ürün bilgileri güncellendi.")
                        st.rerun()
                    except sqlite3.IntegrityError:
                        st.error("Bu isimde başka bir ürün zaten kayıtlı.")

            st.divider()
            st.markdown("#### Ürünü sil")
            st.caption("Dikkat: Bu işlem ürünün geçmiş satış kayıtlarını da siler.")
            if st.button(f"'{prod_row['name']}' ürününü kalıcı olarak sil", type="primary"):
                delete_product(selected_id)
                st.success("Ürün ve satış geçmişi silindi.")
                st.rerun()

# ========================= SATIŞ İŞLEMLERİ =========================
elif page == "Satış İşlemleri":
    st.subheader("Satış İşlemleri")
    products = products_df()

    if products.empty:
        st.info("Satış kaydetmeden önce Stok Yönetimi bölümünden ürün ekle.")
    else:
        options = {
            f"{r['name']} — stok: {r['stock']}": int(r["id"])
            for _, r in products.iterrows()
        }
        with st.form("sale_form"):
            selected = st.selectbox("Ürün", list(options.keys()))
            quantity = st.number_input("Satış miktarı", min_value=1, value=1, step=1)
            sale_day = st.date_input("Satış tarihi", value=date.today())
            save_sale = st.form_submit_button("Satışı kaydet", use_container_width=True)
        if save_sale:
            ok, message = record_sale(options[selected], int(quantity), sale_day)
            if ok:
                st.success(message)
                st.rerun()
            else:
                st.error(message)

    st.divider()
    st.markdown("#### Geçmiş satışları CSV ile aktar")
    st.write(
        "CSV sütunları: `product_name`, `date`, `quantity`. "
        "Ürün adları sistemdeki ürün adlarıyla aynı olmalı."
    )
    upload = st.file_uploader("CSV dosyası", type=["csv"])
    if upload is not None and st.button("CSV satışlarını içe aktar"):
        try:
            imported, skipped = import_csv(upload)
            st.success(f"{imported} kayıt aktarıldı; {skipped} kayıt atlandı.")
            st.rerun()
        except Exception as exc:
            st.error(f"CSV aktarılamadı: {exc}")

    st.divider()
    st.markdown("#### Satış geçmişi")
    if sales.empty:
        st.info("Henüz satış kaydı bulunmuyor.")
    else:
        display_sales = sales.copy()
        display_sales["sale_date"] = display_sales["sale_date"].dt.strftime("%Y-%m-%d")
        st.dataframe(
            display_sales[["product_name", "sale_date", "quantity"]].rename(
                columns={
                    "product_name": "Ürün",
                    "sale_date": "Tarih",
                    "quantity": "Miktar",
                }
            ),
            hide_index=True,
            use_container_width=True,
        )

# ========================= TALEP TAHMİNİ =========================
elif page == "Talep Tahmini":
    st.subheader("Talep Tahmini")
    st.write(
        "Her ürün için son 90 günlük satış toplamı ve günlük ortalama "
        "kullanılarak önümüzdeki 30 günün tahmini talebi hesaplanır."
    )
    if products.empty:
        st.info("Önce ürün ekle veya sol menüden örnek verileri yükle.")
    else:
        rows = []
        for _, product in products.iterrows():
            result = forecast_from_df(sales, int(product["id"]))
            if result is None:
                continue
            rows.append({
                "Ürün": product["name"],
                "Son 90 gün satış": result["total"],
                "Günlük ortalama": round(result["daily_average"], 2),
                "Önümüzdeki 30 gün tahmini": result["forecast"],
            })
        if not rows:
            st.info("Henüz satış verisi bulunmuyor.")
        else:
            forecast_df = pd.DataFrame(rows)
            st.dataframe(forecast_df, hide_index=True, use_container_width=True)
            st.bar_chart(
                forecast_df.set_index("Ürün")[["Önümüzdeki 30 gün tahmini"]]
            )

            st.divider()
            st.markdown("#### Ürün bazlı son 90 gün satış trendi")
            prod_map = {r["name"]: int(r["id"]) for _, r in products.iterrows()}
            chosen_name = st.selectbox("Grafiğini görmek istediğin ürün", list(prod_map.keys()))
            chosen_id = prod_map[chosen_name]
            trend_df = sales[sales["product_id"] == chosen_id].copy()
            if not trend_df.empty:
                daily_trend = trend_df.groupby("sale_date")["quantity"].sum().sort_index()
                st.line_chart(daily_trend)
            else:
                st.info("Bu ürün için henüz satış verisi yok.")

# ========================= SİPARİŞ ÖNERİLERİ =========================
elif page == "Sipariş Önerileri":
    st.subheader("Akıllı Sipariş Önerileri")
    st.write(
        "Öneri hesabı: 30 günlük tahmini talep + minimum stok tamponu "
        "− mevcut stok. Sonuç sıfırın altındaysa sipariş önerilmez."
    )
    if products.empty:
        st.info("Önce ürün ekle veya örnek verileri yükle.")
    else:
        rows = []
        for _, product in products.iterrows():
            result = forecast_from_df(sales, int(product["id"]))
            if result is None:
                continue
            forecast = result["forecast"]
            recommended = order_quantity(
                int(product["stock"]),
                forecast,
                int(product["min_stock"]),
            )
            est_cost = recommended * float(product["unit_cost"])
            rows.append({
                "Ürün": product["name"],
                "Mevcut stok": int(product["stock"]),
                "30 günlük tahmin": forecast,
                "Minimum stok": int(product["min_stock"]),
                "Önerilen sipariş": recommended,
                "Birim maliyet (TL)": float(product["unit_cost"]),
                "Tahmini tutar (TL)": est_cost,
            })

        if not rows:
            st.info("Sipariş önerisi için satış verisi bulunmuyor.")
        else:
            result_df = pd.DataFrame(rows)
            needs_order = result_df[result_df["Önerilen sipariş"] > 0]
            total_budget = float(needs_order["Tahmini tutar (TL)"].sum()) if not needs_order.empty else 0.0

            b1, b2 = st.columns(2)
            b1.metric("Sipariş önerilen ürün sayısı", len(needs_order))
            b2.metric("Toplam tahmini sipariş bütçesi", f"{total_budget:,.2f} TL")

            st.dataframe(result_df, hide_index=True, use_container_width=True)

            if needs_order.empty:
                st.success("Şu anda sipariş önerilen ürün yok.")
            else:
                st.warning(f"{len(needs_order)} ürün için sipariş öneriliyor.")
                st.download_button(
                    "Sipariş listesini CSV indir",
                    data=needs_order.to_csv(index=False).encode("utf-8-sig"),
                    file_name="smartstock_siparis_onerileri.csv",
                    mime="text/csv",
                )

st.divider()
st.caption(
    "SmartStock • Veriler smartstock.db dosyasında saklanır. "
    "Talep tahmini son 90 günlük basit hareketli ortalama yöntemidir."
)